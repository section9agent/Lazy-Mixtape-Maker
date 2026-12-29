"""Preset repositories: places with .milk files that the user adds to the MilkDrop browser.

What can be added: a GitHub or GitLab project (or a folder of one), an archive.org item, a web page or folder listing with
links to .milk or .zip files, a link straight to a .zip or a .milk, and a .zip on this computer.

look(link) finds out what's there. build(found, zips) keeps it, as <data>/milkdrop/repos/<id>/:
  repo.json     its name, link and list of presets
  pack.zip      the presets and pictures out of its zip files (nothing else is taken from them)
  presets/      presets that are files of their own online: each is downloaded when it's looked at, and kept
  textures/     the pictures that presets draw with, once one of them needs them
Everything here comes from strangers, so names are cleaned, sizes are limited, and nothing is run but the presets themselves."""
from __future__ import annotations

import hashlib
import html.parser
import io
import json
import re
import shutil
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urldefrag, urljoin, urlsplit

from . import milkdrop
from .milkdrop import TEX_EXT, MilkError

MAX_MILK, MAX_PIC, MAX_ZIP = 4 << 20, 32 << 20, 2 << 30           # bytes: a preset, a picture, a zip file
MAX_PICS, MAX_FILES, MAX_PAGES, MAX_DEEP = 1 << 30, 100_000, 300, 6
OTHER = (".milk2", ".milk3", ".rar", ".7z")                       # things that can't be used, but are worth a word
GITHUB, GITHUB_RAW, GITHUB_ZIP = "https://api.github.com", "https://raw.githubusercontent.com", "https://codeload.github.com"
ARCHIVE = "https://archive.org"


class Missing(OSError):
    """There's nothing at that address."""


def _host(url: str) -> str:
    return urlsplit(url).hostname or url


def _open(url: str, timeout: float = 30.0):
    import urllib.error
    import urllib.request

    from . import __version__
    if urlsplit(url).scheme not in ("http", "https"):
        raise OSError("Only web links (http or https) can be added.")
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"LazyMixtapeMaker/{__version__}"}), timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise Missing(f"There's nothing at that link ({_host(url)} says it doesn't exist).") from None
        if e.code in (403, 429):
            raise OSError(f"{_host(url)} won't let the app in right now. Try again later, or download the zip yourself and add that.") from None
        raise OSError(f"{_host(url)} answered with error {e.code}.") from None
    except (OSError, ValueError) as e:
        raise OSError(f"{_host(url)} can't be reached. Check the link, and that this computer is online. ({getattr(e, 'reason', e)})") from None


def _read(url: str, limit: int) -> bytes:
    with _open(url) as r:
        try:
            data = r.read(limit + 1)
        except Exception as e:  # noqa: BLE001 - cut off half way
            raise OSError(f"The download from {_host(url)} was cut off: {e}") from None
    if len(data) > limit:
        raise OSError(f"That file is too big ({_host(url)}).")
    return data


def _safe_url(url: str) -> str:
    """Spaces and other letters that may not be in an address as they are."""
    return quote(url, safe="/%:@!$&'()*+,;=~-._?#[]")


def _clean_name(name: str) -> str:
    """A path inside a repository: forward slashes, no "..", no drive, nothing that Windows or a zip would trip over."""
    parts = [re.sub(r'[\x00-\x1f<>:"|?*]', "_", p).strip() for p in name.replace("\\", "/").split("/")]
    return "/".join(p for p in parts if p not in ("", ".", ".."))


# -------------------------------------------------------------------------------------- what's at a link
@dataclass
class Found:
    url: str
    name: str
    files: list = field(default_factory=list)              # presets that are files of their own: [path, address, version]
    pics: list = field(default_factory=list)               # pictures, the same way
    zips: list = field(default_factory=list)               # zip files: [name, address or path]
    other: dict = field(default_factory=dict)              # {".milk2": how many, …}

    def take(self, path: str, url: str, version: str = "") -> None:
        ext = PurePosixPath(path).suffix.lower()
        if ext == ".milk":
            if len(self.files) < MAX_FILES:
                self.files.append([_clean_name(path), url, version])
        elif ext in TEX_EXT:
            self.pics.append([_clean_name(path), url, version])
        elif ext == ".zip":
            self.zips.append([_clean_name(path), url])
        elif ext in OTHER:
            self.other[ext] = self.other.get(ext, 0) + 1


def nothing(other: dict) -> str:
    """What to say when there are no presets."""
    if other.get(".milk2") or other.get(".milk3"):
        return "There are only .milk2 or .milk3 presets there. Those are for MilkDrop 3, and the app can't draw them. It needs .milk files."
    if other.get(".rar") or other.get(".7z"):
        return "The presets there are in RAR or 7z files, which the app can't open. Unpack one, zip it up again, and add that .zip."
    return ("No .milk or .zip files were found there. Some sites hide their files behind buttons or a sign-in: "
            "if so, download the zip yourself and add it with “Zip on this computer…”.")


class _Links(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.title, self._in = [], "", False

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links += [v for k, v in attrs if k == "href" and v]
        self._in = tag == "title"

    def handle_endtag(self, tag):
        self._in = False

    def handle_data(self, data):
        if self._in:
            self.title += data


def _github(f: Found, owner: str, repo: str, ref: str, sub: str) -> None:
    base = f"{GITHUB}/repos/{owner}/{repo}"
    try:
        sha = json.loads(_read(f"{base}/commits/{quote(ref)}", 32 << 20))["sha"]
        tree = json.loads(_read(f"{base}/git/trees/{sha}?recursive=1", 64 << 20))
        if tree.get("truncated"):
            raise ValueError("too long a list")
    except Missing:
        raise Missing("There's no public GitHub project at that link.") from None
    except (OSError, ValueError, KeyError, TypeError):      # (GitHub answers 60 questions an hour; its zips aren't counted)
        f.zips.append([f"{repo}.zip", f"{GITHUB_ZIP}/{owner}/{repo}/zip/{quote(ref)}" + (f"#{sub}" if sub else "")])
        return
    for it in tree["tree"]:
        p = it["path"]
        if it.get("type") == "blob" and (not sub or p.startswith(sub + "/")):
            f.take(p[len(sub) + 1:] if sub else p, f"{GITHUB_RAW}/{owner}/{repo}/{sha}/{quote(p)}", it.get("sha", ""))


def _page(f: Found, url: str, body: bytes, say, stop) -> None:
    """A web page, and (in a folder listing) the folders under it."""
    base = urljoin(url, ".")
    seen, todo, first = {url, base}, [(url, body, 0)], True
    pages, took = 0, set()
    while todo:
        if stop():
            raise MilkError("Cancelled")
        at, body, deep = todo.pop(0)
        if body is None:
            try:
                body = _read(at, 16 << 20)
            except OSError:
                continue
        pages += 1
        say(f"Looking around… {len(f.files):,} presets in {pages} page{'s' if pages > 1 else ''}", min(.95, pages / (pages + len(todo) + 1)))
        ps = _Links()
        ps.feed(body.decode("utf-8", "replace"))
        if first and ps.title.strip():
            title = re.sub(r"\s+", " ", ps.title).strip()
            if not title.lower().startswith(("index of", "directory listing", "listing of")):
                f.name = title[:60]
        first = False
        for h in ps.links:
            try:
                u = _safe_url(urldefrag(urljoin(at, h.strip()))[0])
                s = urlsplit(u)
            except ValueError:
                continue
            if s.scheme not in ("http", "https") or u in seen:
                continue
            path = unquote(s.path)
            if PurePosixPath(path).suffix.lower() in (".milk", ".zip", *TEX_EXT, *OTHER):
                if u not in took:
                    took.add(u)
                    f.take(unquote(u[len(base):]) if u.startswith(base) and not s.query else PurePosixPath(path).name, u)
            elif u.startswith(base) and u.endswith("/") and not s.query and deep < MAX_DEEP and len(seen) < MAX_PAGES:
                seen.add(u)
                todo.append((u, None, deep + 1))


def look(link: str, progress=None, cancel=None) -> Found:
    """What presets are there at a link (or in a zip on this computer)? Raises an OSError or MilkError that says what's wrong."""
    say, stop = progress or (lambda *_: None), cancel or (lambda: False)
    link = link.strip().strip('"')
    if not link:
        raise MilkError("Type or paste a link first.")
    if "://" not in link:
        p = Path(link).expanduser()
        if p.is_file():
            if not zipfile.is_zipfile(p):
                raise MilkError(f"{p.name} isn't a zip file.")
            return Found(str(p), p.stem, zips=[[p.name, str(p)]])
        if link.startswith(("/", "\\", "~")) or re.match(r"[A-Za-z]:[\\/]", link):
            raise MilkError("There's no such file on this computer.")
        link = "https://" + link
    url = _safe_url(link)
    s = urlsplit(url)
    if s.scheme not in ("http", "https") or not s.hostname:
        raise MilkError("That isn't a web link. It should look like https://…")
    say("Looking at the link…", .02)
    host, parts = s.hostname.lower().removeprefix("www."), [unquote(p) for p in s.path.split("/") if p]
    f = Found(link, unquote(PurePosixPath(s.path).stem) or s.hostname)

    if host == "github.com" and len(parts) >= 2:
        owner, repo, kind, rest = parts[0], parts[1].removesuffix(".git"), parts[2] if len(parts) > 2 else "", parts[3:]
        if kind in ("blob", "raw") and len(rest) > 1:
            url = f"{GITHUB_RAW}/{owner}/{repo}/" + quote("/".join(rest))
        elif not (kind == "archive" or rest[:1] == ["download"]):
            tree = kind == "tree" and rest
            sub = "/".join(rest[1:]) if tree else ""
            f.name = PurePosixPath(sub).name if sub else repo
            _github(f, owner, repo, rest[0] if tree else "HEAD", sub)
            return _checked(f)
    elif host == "gitlab.com" and len(parts) >= 2 and not s.path.lower().endswith((".zip", ".milk")):
        project = parts[:parts.index("-")] if "-" in parts else parts
        f.name = project[-1]
        f.zips.append([f"{f.name}.zip", f"https://gitlab.com/{quote('/'.join(project))}/-/archive/HEAD/{quote(f.name)}-HEAD.zip"])
        return _checked(f)
    elif host == "archive.org" and len(parts) >= 2 and parts[0] in ("details", "download") and len(parts) == 2:
        try:
            meta = json.loads(_read(f"{ARCHIVE}/metadata/{quote(parts[1])}", 64 << 20))
        except ValueError:
            meta = {}
        if not meta.get("files"):
            raise Missing("There's no such item on archive.org.")
        title = (meta.get("metadata") or {}).get("title") or parts[1]
        f.name = str(title[0] if isinstance(title, list) else title)[:60]
        for it in meta["files"]:
            if it.get("source", "original") == "original":  # (not the thumbnails that archive.org makes)
                f.take(it["name"], f"{ARCHIVE}/download/{quote(parts[1])}/{quote(it['name'])}")
        return _checked(f)

    with _open(url) as r:
        try:
            head = r.read(4096)
            at = r.geturl()
            if head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
                name = unquote(PurePosixPath(urlsplit(at).path).name) or "presets.zip"
                f.zips.append([name if name.lower().endswith(".zip") else name + ".zip", url])
                return _checked(f)
            if head[:4] == b"Rar!" or head[:2] == b"7z":
                raise MilkError(nothing({".rar": 1}))
            body = head + r.read(16 << 20)
        except (OSError, MilkError):
            raise
        except Exception as e:  # noqa: BLE001 - cut off half way
            raise OSError(f"The download from {_host(url)} was cut off: {e}") from None
    text = body[:MAX_MILK].decode("utf-8", "replace")
    if "<html" not in text[:4096].lower() and milkdrop.looks_like_preset(text):
        name = unquote(PurePosixPath(urlsplit(at).path).name)
        f.take(name if name.lower().endswith(".milk") else (name or "Preset") + ".milk", url)
        return _checked(f)
    _page(f, _safe_url(at), body, say, stop)
    return _checked(f)


def _checked(f: Found) -> Found:
    if not f.files and not f.zips:
        raise MilkError(nothing(f.other))
    return f


# -------------------------------------------------------------------------------------- keeping it
def folder(rid: str) -> Path:
    return milkdrop._own() / "repos" / rid


def _get_zip(url: str, to: Path, say, stop) -> None:
    with _open(url, 60.0) as r, open(to, "wb") as f:
        total, done = int(r.headers.get("Content-Length") or 0), 0
        if total > MAX_ZIP:
            raise MilkError(f"That zip is too big ({total / 1e9:.1f} GB). The most is {MAX_ZIP / 1e9:.0f} GB.")
        while True:
            if stop():
                raise MilkError("Cancelled")
            try:
                chunk = r.read(1 << 18)
            except Exception as e:  # noqa: BLE001 - cut off half way
                raise OSError(f"The download from {_host(url)} was cut off: {e}") from None
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if done > MAX_ZIP:
                raise MilkError(f"That zip is too big. The most is {MAX_ZIP / 1e9:.0f} GB.")
            say(f"Downloading… {done / 1e6:.0f}" + (f" of {total / 1e6:.0f} MB" if total else " MB"),
                done / total if total else done / (done + 3e7))
    if total and done < total:
        raise OSError(f"The download from {_host(url)} was cut off. Please try again.")


class _Packer:
    """Takes the presets and pictures out of zip files, into one."""

    def __init__(self, out: zipfile.ZipFile, say, stop):
        self.out, self.say, self.stop = out, say, stop
        self.files, self.pics, self.other, self.names, self.room, self.locked = [], [], {}, set(), MAX_PICS, 0

    def add(self, src, under: str, sub: str = "", deep: int = 0) -> None:
        try:
            z = zipfile.ZipFile(src)
        except zipfile.BadZipFile:
            if deep:
                return
            raise MilkError("That zip file is damaged, or isn't really a zip.") from None
        with z:
            infos = z.infolist()
            top = {i.filename.split("/")[0] for i in infos}
            root = f"{top.pop()}/{sub}/" if sub and len(top) == 1 else ""       # (a folder of a GitHub project's zip)
            for k, i in enumerate(infos):
                if k % 200 == 0:
                    if self.stop():
                        raise MilkError("Cancelled")
                    self.say(f"Unpacking… {len(self.files):,} presets", k / len(infos))
                if i.is_dir() or not i.filename.startswith(root):
                    continue
                name = _clean_name(i.filename[len(root):])
                base, ext = PurePosixPath(name).name, PurePosixPath(name).suffix.lower()
                if base.startswith(".") or name.startswith("__MACOSX/"):
                    continue
                if ext in OTHER:
                    self.other[ext] = self.other.get(ext, 0) + 1
                if ext not in (".milk", ".zip", *TEX_EXT):
                    continue
                if i.flag_bits & 1:
                    self.locked += 1
                    continue
                limit = MAX_MILK if ext == ".milk" else MAX_PIC if ext != ".zip" else 512 << 20
                if i.file_size > limit or (ext == ".zip" and deep >= 2) or len(self.files) >= MAX_FILES:
                    continue
                try:
                    with z.open(i) as f:                     # (no more than it said it would be)
                        data = f.read(limit)
                except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError, ValueError, RuntimeError):
                    continue
                if ext == ".zip":
                    self.add(io.BytesIO(data), f"{under}{name[:-4]}/", deep=deep + 1)
                    continue
                if ext != ".milk":
                    self.room -= len(data)
                    if self.room < 0:
                        continue
                name = under + name
                if name.lower() in self.names:
                    continue
                self.names.add(name.lower())
                self.out.writestr(name, data)
                (self.files if ext == ".milk" else self.pics).append([name, "", ""])


def _tidy(files: list) -> list:
    """[[shown, path, address, version]]: without the folders that all of them are in."""
    dirs = [PurePosixPath(f[0]).parts[:-1] for f in files]
    n = 0
    while dirs and all(len(d) > n and d[n] == dirs[0][n] for d in dirs):
        n += 1
    rows = [["/".join(PurePosixPath(f[0]).parts[n:]), *f] for f in files]
    return sorted(rows, key=lambda r: ([p.lower() for p in PurePosixPath(r[0]).parts[:-1]], r[0].lower()))


def build(f: Found, zips: list | None = None, progress=None, cancel=None) -> dict:
    """Keep what look() found (zips: only these of its zip files). A repository with the same link is replaced. -> its repo.json"""
    say, stop = progress or (lambda *_: None), cancel or (lambda: False)
    zips = f.zips if zips is None else zips
    rid = hashlib.sha1(f.url.encode()).hexdigest()[:12]
    home = folder(rid)
    home.mkdir(parents=True, exist_ok=True)
    raw, part = home / "download.part", home / "pack.part"
    files, pics, other, locked = list(f.files), list(f.pics), dict(f.other), 0
    try:
        if zips:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
                pk = _Packer(out, None, stop)
                for k, (name, where) in enumerate(zips):
                    def part_of(a, b, k=k):
                        return lambda m, x: say(m if len(zips) == 1 else f"{name}: {m}", (k + a + (b - a) * min(1.0, x)) / len(zips))
                    src, _, sub = where, "", ""
                    if "://" in where:
                        src, _, sub = where.partition("#")
                        _get_zip(src, raw, part_of(0, .7), stop)
                        src = raw
                    elif not Path(where).is_file():
                        raise MilkError(f"The zip isn't there any more: {where}")
                    pk.say = part_of(.7, 1)
                    pk.add(src, "" if len(zips) == 1 and not files else f"{_clean_name(name)[:-4]}/", sub)
            files, pics, locked = files + pk.files, pics + pk.pics, pk.locked
            for k, v in pk.other.items():
                other[k] = other.get(k, 0) + v
        if not files:
            raise MilkError("That zip has a password, so the app can't open it." if locked else nothing(other))
        old = home / "pack.zip"
        milkdrop.let_go(old)
        if zips:
            part.replace(old)
        else:
            old.unlink(missing_ok=True)
        shutil.rmtree(home / "textures", ignore_errors=True)
        repo = {"id": rid, "name": f.name.strip() or "Presets", "url": f.url, "zips": zips, "files": _tidy(files), "pics": pics, "other": other}
        tmp = home / "repo.part"
        tmp.write_text(json.dumps(repo, separators=(",", ":")), encoding="utf-8")
        tmp.replace(home / "repo.json")
        return repo
    finally:
        for x in (raw, part):
            x.unlink(missing_ok=True)
        if not (home / "repo.json").is_file():
            shutil.rmtree(home, ignore_errors=True)


def update(repo: dict, progress=None, cancel=None) -> dict:
    """Look at a repository's link again: the zip files that were chosen before, and whatever presets are there now."""
    f = look(repo["url"], progress, cancel)
    f.name = repo["name"]
    had = {n for n, _ in repo.get("zips", [])}
    return build(f, [z for z in f.zips if z[0] in had] if had else ([] if f.files else None), progress, cancel)


def all_repos() -> list[dict]:
    out = []
    for j in (milkdrop._own() / "repos").glob("*/repo.json"):
        try:
            r = json.loads(j.read_text(encoding="utf-8"))
            if r["id"] == j.parent.name and r["files"] and r["name"]:
                out.append(r)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(out, key=lambda r: r["name"].lower())


def remove(rid: str) -> None:
    """Forget a repository (visuals added from it stay: they're kept with the user's own)."""
    home = folder(rid)
    milkdrop.let_go(home / "pack.zip")
    (home / "repo.json").unlink(missing_ok=True)
    shutil.rmtree(home, ignore_errors=True)


# -------------------------------------------------------------------------------------- its presets
class Preset(milkdrop.Online):
    """One preset of a repository."""

    def __init__(self, repo: dict, row: list):
        shown, self.path, self.url, self.version = row
        super().__init__(shown)
        self.src, self.repo = repo["id"], repo

    def _kept(self) -> Path:
        return folder(self.src) / "presets" / (hashlib.sha1((self.version or self.url).encode()).hexdigest()[:24] + ".milk")

    def here(self) -> bool:
        return not self.url or super().here()

    def _get(self) -> bytes:
        return _read(self.url, MAX_MILK)

    def read_text(self, encoding: str = "utf-8", errors: str = "strict") -> str:
        if self.url:
            return super().read_text(encoding, errors)
        return milkdrop.Packed(folder(self.src) / "pack.zip", self.path).read_text(encoding, errors)

    def pictures(self, text: str) -> dict[str, Path]:
        """The repository's pictures that this preset draws with: {name: file}. (Downloaded or unpacked when first needed.)"""
        want, out = milkdrop.referenced_textures(text), {}
        if not want:
            return out
        near = str(PurePosixPath(self.path).parent)          # one that's beside the preset goes first
        for name, url, _v in sorted(self.repo["pics"], key=lambda x: str(PurePosixPath(x[0]).parent) != near):
            p = PurePosixPath(name)
            if p.stem.lower() not in want or p.stem.lower() in {Path(n).stem.lower() for n in out}:
                continue
            f = folder(self.src) / "textures" / p.name
            if not f.is_file():
                try:
                    data = _read(url, MAX_PIC) if url else milkdrop.Packed(folder(self.src) / "pack.zip", name).read_bytes()
                    f.parent.mkdir(parents=True, exist_ok=True)
                    part = f.with_name(f"{p.name}.{threading.get_ident()}.part")
                    part.write_bytes(data)
                    part.replace(f)
                except OSError:
                    continue
            out[p.name] = f
        return out

    def __str__(self) -> str:
        return f"repo:{self.src}:{self.inner}"


def browse(repo: dict) -> dict[str, list]:
    """Folder -> presets, like milkdrop.browse()."""
    out: dict[str, list] = {}
    for row in repo["files"]:
        p = Preset(repo, row)
        out.setdefault(milkdrop.category_of(p) or "Presets", []).append(p)
    return out
