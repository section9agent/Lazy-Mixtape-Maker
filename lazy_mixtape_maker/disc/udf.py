"""Disc images: a file tree in the form that DVD and Blu-ray players read, written straight into an .iso.

  "dvd"     UDF 1.02 with an ISO 9660 "bridge" beside it, as DVD-Video asks for
  "bluray"  UDF 2.50 with its directory kept twice (the "metadata partition"), as Blu-ray asks for

Files are written one after another, each in one piece, and go to their final place at once: a 25 GB movie is never
copied. What describes them goes into space kept free for it at the front, when the image is closed."""
from __future__ import annotations

import binascii
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

SECTOR = 2048
MAX_EXTENT = 0x3FFFF800             # the longest stretch one entry can describe (just under 1 GB)
WHO = "*Lazy Mixtape Maker"


class DiscError(Exception):
    pass


# ------------------------------------------------------------------ the pieces descriptors are made of
def cs0(text: str, limit: int) -> bytes:
    """Text as UDF stores it: one byte a character when that's enough, else two."""
    try:
        return b"\x08" + text.encode("latin-1")[:limit - 1]
    except UnicodeEncodeError:
        raw = text.encode("utf-16-be")[:(limit - 1) // 2 * 2]
        if len(raw) >= 2 and 0xD8 <= raw[-2] <= 0xDB:          # (not half a character at the end)
            raw = raw[:-2]
        return b"\x10" + raw


def dstring(text: str, size: int) -> bytes:
    if not text:
        return bytes(size)
    b = cs0(text, size - 1)
    return b.ljust(size - 1, b"\0") + bytes([len(b)])


def charspec() -> bytes:
    return b"\0" + b"OSTA Compressed Unicode".ljust(63, b"\0")


def regid(name: str, suffix: bytes = b"") -> bytes:
    return b"\0" + name.encode("ascii").ljust(23, b"\0") + suffix.ljust(8, b"\0")


def stamp(t: float) -> bytes:
    lt = time.localtime(t)
    offset = (lt.tm_gmtoff or 0) // 60
    return struct.pack("<HhBBBBBBBB", 0x1000 | (offset & 0xFFF), lt.tm_year, lt.tm_mon, lt.tm_mday, lt.tm_hour, lt.tm_min,
                       min(59, lt.tm_sec), 0, 0, 0)


def long_ad(length: int, block: int, part: int, unique: int = 0) -> bytes:
    return struct.pack("<IIHHI", length, block, part, 0, unique)


def descriptor(ident: int, location: int, body: bytes, version: int, crc_len: int | None = None) -> bytes:
    """A descriptor with its tag: what it is, where it is, and checksums over the lot."""
    n = len(body) if crc_len is None else crc_len
    tag = bytearray(struct.pack("<HHBBHHHI", ident, version, 0, 0, 1, binascii.crc_hqx(body[:n], 0), n, location))
    tag[4] = (sum(tag) - tag[4]) & 0xFF
    return bytes(tag) + body


def blocks(n: int) -> int:
    return -(-n // SECTOR)


def pad(b: bytes, size: int = SECTOR) -> bytes:
    return b.ljust(-(-len(b) // size) * size, b"\0")


# ------------------------------------------------------------------ files and folders
@dataclass
class Node:
    name: str
    folder: bool
    parent: "Node | None" = None
    start: int = 0                  # sector in the image
    size: int = 0                   # bytes
    children: dict = field(default_factory=dict)
    icb: int = 0                    # where its entry is, in the directory's own block numbers
    data: int = 0                   # where a folder's list is
    unique: int = 0

    @property
    def path(self) -> str:
        return self.name if self.parent is None or self.parent.parent is None else f"{self.parent.path}/{self.name}"

    def walk(self):
        yield self
        for c in self.children.values():
            yield from c.walk()

    @property
    def depth_links(self) -> int:
        return 1 + sum(c.folder for c in self.children.values())


class DiscImage:
    """An .iso being written.

    f = image.create("BDMV/STREAM/00001.m2ts"); f.write(...); f.close()      one file at a time
    image.reserve("VIDEO_TS/VIDEO_TS.IFO", size)  ...  image.fill(name, data)    a place kept for later
    image.put(sector, data)                                                  changing what's been written"""

    def __init__(self, path, label: str, kind: str = "dvd"):
        assert kind in ("dvd", "bluray")
        self.path, self.kind, self.when = Path(path), kind, time.time()
        self.label = (label or "MIXTAPE").strip()
        self.root = Node("", True)
        self.version = 2 if kind == "dvd" else 3
        self.udf = b"\x02\x01" if kind == "dvd" else b"\x50\x02"
        self.out = open(self.path, "w+b", buffering=1 << 20)      # noqa: SIM115 - closed by close() or discard()
        self._writer: FileInImage | None = None
        if kind == "dvd":
            self.part, self.next = 257, 288                       # (288: the first multiple of 16 with room before it)
        else:
            self.part, self.meta, self.meta_len = 288, 320, 320   # sectors; the directory gets 640 KB
            self.next = self.meta + self.meta_len
        self._at(self.next)

    # -- writing
    def _at(self, sector: int) -> None:
        self.out.seek(sector * SECTOR)

    def _node(self, path: str) -> Node:
        n = self.root
        *folders, name = path.split("/")
        for f in folders:
            n = n.children.get(f) or self._add(n, f, True)
        if name in n.children:
            raise DiscError(f"{path} is on the disc already")
        return self._add(n, name, False)

    @staticmethod
    def _add(parent: Node, name: str, folder: bool) -> Node:
        c = parent.children[name] = Node(name, folder, parent)
        return c

    def folder(self, path: str) -> None:
        n = self.root
        for f in path.split("/"):
            n = n.children.get(f) or self._add(n, f, True)

    def align(self, to: int) -> None:
        self.next = -(-self.next // to) * to

    def create(self, path: str, align: int = 1) -> "FileInImage":
        if self._writer is not None:
            raise DiscError("one file at a time")
        self.align(align)
        n = self._node(path)
        n.start = self.next
        self._at(self.next)
        self._writer = FileInImage(self, n)
        return self._writer

    def reserve(self, path: str, size: int, align: int = 1) -> Node:
        self.align(align)
        n = self._node(path)
        n.start, n.size = self.next, size
        self.next += blocks(size)
        return n

    def add(self, path: str, data: bytes, align: int = 1) -> Node:
        n = self.reserve(path, len(data), align)
        self.put(n.start, data)
        return n

    def put(self, sector: int, data: bytes) -> None:
        self._at(sector)
        self.out.write(data)

    def get(self, sector: int, count: int = 1) -> bytes:
        self._at(sector)
        return self.out.read(count * SECTOR)

    @property
    def used(self) -> int:
        """Bytes so far (a little more is added at the end)."""
        return self.next * SECTOR

    def discard(self) -> None:
        self.out.close()
        try:
            self.path.unlink()
        except OSError:
            pass

    # -- finishing
    def close(self) -> int:
        """Write what describes the files. -> the image's size in bytes."""
        assert self._writer is None
        size = self._finish_dvd() if self.kind == "dvd" else self._finish_bluray()
        self.out.flush()
        self.out.truncate(size)
        self.out.close()
        return size

    def _sequence(self, first: int, part_len: int, maps: bytes, contents: bytes, integrity: tuple[int, int]) -> bytes:
        """The volume's own description: which kind of disc, where its files begin."""
        v, udf = self.version, self.udf
        who, app = regid(WHO), regid("*Lazy Mixtape Maker")
        domain = regid("*OSTA UDF Compliant", udf + b"\x03")
        set_id = f"{int(self.when) & 0xFFFFFFFF:08X}{abs(hash(self.label)) & 0xFFFFFFFF:08X}{self.label}"
        pvd = (struct.pack("<II", 0, 0) + dstring(self.label, 32) + struct.pack("<HHHHII", 1, 1, 2, 2, 1, 1)
               + dstring(set_id, 128) + charspec() + charspec() + bytes(16) + app + stamp(self.when) + who + bytes(64)
               + struct.pack("<IH", 0, 1) + bytes(22))
        lv = (charspec() + dstring(self.label, 128) + bytes(108) + who + bytes(128))
        iuvd = struct.pack("<I", 1) + regid("*UDF LV Info", udf) + lv
        pd = (struct.pack("<IHH", 2, 1, 0) + regid("+NSR02" if v == 2 else "+NSR03") + bytes(128)
              + struct.pack("<III", 1, self.part, part_len) + who + bytes(128 + 156))
        lvd = (struct.pack("<I", 3) + charspec() + dstring(self.label, 128) + struct.pack("<I", SECTOR) + domain + contents
               + struct.pack("<II", len(maps), 1 if v == 2 else 2) + who + bytes(128)
               + struct.pack("<II", integrity[1] * SECTOR, integrity[0]) + maps)
        usd = struct.pack("<II", 4, 0)
        out = b""
        for k, (ident, body) in enumerate(((1, pvd), (4, iuvd), (5, pd), (6, lvd), (7, usd), (8, bytes(496)))):
            out += pad(descriptor(ident, first + k, body, v))
        return out

    def _integrity(self, at: int, sizes: list[int], files: int, folders: int, unique: int) -> bytes:
        n = len(sizes)
        udf = self.udf * 3
        body = (stamp(self.when) + struct.pack("<III", 1, 0, 0) + struct.pack("<Q", unique) + bytes(24)
                + struct.pack("<II", n, 46) + bytes(4 * n) + struct.pack(f"<{n}I", *sizes) + regid(WHO)
                + struct.pack("<II", files, folders) + udf)
        return pad(descriptor(9, at, body, self.version)) + pad(descriptor(8, at + 1, bytes(496), self.version))

    def _anchor(self, at: int, main: tuple[int, int], spare: tuple[int, int]) -> bytes:
        body = struct.pack("<IIII", main[1] * SECTOR, main[0], spare[1] * SECTOR, spare[0]) + bytes(480)
        return pad(descriptor(2, at, body, self.version))

    def _file_set(self, at: int, root: bytes, streams: bytes) -> bytes:
        body = (stamp(self.when) + struct.pack("<HHIIII", 3, 3, 1, 1, 0, 0) + charspec() + dstring(self.label, 128) + charspec()
                + dstring(self.label, 32) + bytes(64) + root + regid("*OSTA UDF Compliant", self.udf + b"\x03") + bytes(16)
                + streams + bytes(32))
        return pad(descriptor(256, at, body, self.version))

    def _names(self, d: Node, block: int, part: int) -> bytes:
        """A folder's list of names (block: where the list itself goes)."""
        size, out = 0x800, bytearray()

        def entry(node: Node, flags: int, name: bytes):
            body = struct.pack("<HBB", 1, flags, len(name)) + long_ad(size, node.icb, part, node.unique) + struct.pack("<H", 0) + name
            body += bytes(-(16 + len(body)) % 4)
            out.extend(descriptor(257, block + len(out) // SECTOR, body, self.version))
        entry(d.parent or d, 0x0A, b"")
        for c in d.children.values():
            entry(c, 0x02 if c.folder else 0x00, cs0(c.name, 255))
        return bytes(out)

    def _extents(self, n: Node) -> list[tuple[int, int]]:
        """(bytes, block in the partition) for each piece of a file."""
        out, left, at = [], n.size, n.start - self.part
        while left > 0:
            k = min(left, MAX_EXTENT)
            out.append((k, at))
            left -= k
            at += blocks(k)
        return out

    # -- DVD: UDF 1.02 and ISO 9660, describing the same files
    def _finish_dvd(self) -> int:
        self.align(16)
        end = self.next                                           # the first sector after the last file
        total = -(-(end + 1) // 16) * 16                          # with an anchor in the last one
        nodes = list(self.root.walk())
        files, folders = [n for n in nodes if not n.folder], [n for n in nodes if n.folder]
        at, unique = 2, 16                                        # (0: the file set, 1: its end)
        for n in nodes:                                           # each entry, and after a folder's its list
            n.icb = at
            at += 1
            if n is not self.root:
                n.unique = unique
                unique += 1
            if n.folder:
                n.data = at
                at += blocks(len(self._names(n, 0, 0)))
        if self.part + at > 288:
            raise DiscError("too many files for the disc's directory")
        self.put(self.part, self._file_set(0, long_ad(SECTOR, self.root.icb, 0), bytes(16)))
        self.put(self.part + 1, pad(descriptor(8, 1, bytes(496), 2)))
        for n in nodes:
            if n.folder:
                names = self._names(n, n.data, 0)
                self.put(self.part + n.data, pad(names))
                size, ads = len(names), struct.pack("<II", len(names), n.data)
            else:
                size, ads = n.size, b"".join(struct.pack("<II", *e) for e in self._extents(n))
            links = n.depth_links if n.folder else 1
            icb = struct.pack("<IHHHBB", 0, 4, 0, 1, 0, 4 if n.folder else 5) + bytes(6) + struct.pack("<H", 0x0200 | 0x20)
            body = (icb + struct.pack("<IIIHBBIQQ", 0xFFFFFFFF, 0xFFFFFFFF, 0x14A5 if n.folder else 0x1084, links, 0, 0, 0,
                                      size, blocks(size)) + stamp(self.when) * 3 + struct.pack("<I", 1) + bytes(16)
                    + regid(WHO) + struct.pack("<QII", n.unique, 0, len(ads)) + ads)
            self.put(self.part + n.icb, pad(descriptor(261, n.icb, body, 2)))
        part_len = end - self.part
        maps, contents = struct.pack("<BBHH", 1, 6, 1, 0), long_ad(SECTOR, 0, 0)
        for first in (32, 48):
            self.put(first, self._sequence(first, part_len, maps, contents, (64, 16)))
        self.put(64, self._integrity(64, [part_len], len(files), len(folders), unique))
        for k in (256, total - 1):
            self.put(k, self._anchor(k, (32, 16), (48, 16)))
        for k, name in enumerate((b"BEA01", b"NSR02", b"TEA01")):
            self.put(18 + k, pad(b"\0" + name + b"\x01"))
        self._iso9660(folders, total)
        return total * SECTOR

    def _iso9660(self, folders: list[Node], total: int) -> None:
        both32 = lambda v: struct.pack("<I", v) + struct.pack(">I", v)  # noqa: E731
        both16 = lambda v: struct.pack("<H", v) + struct.pack(">H", v)  # noqa: E731
        lt = time.localtime(self.when)
        zone = max(-48, min(52, (lt.tm_gmtoff or 0) // 900))
        date = struct.pack("<BBBBBBb", lt.tm_year - 1900, lt.tm_mon, lt.tm_mday, lt.tm_hour, lt.tm_min, min(59, lt.tm_sec), zone)
        where = {id(f): 84 + k for k, f in enumerate(folders)}    # one sector each is plenty

        def record(start, size, flags, name):
            r = b"\0" + both32(start) + both32(size) + date + bytes([flags, 0, 0]) + both16(1) + bytes([len(name)]) + name
            r += bytes((len(r) + 1) % 2)
            return bytes([len(r) + 1]) + r
        for f in folders:
            up = f.parent or f
            d = record(where[id(f)], SECTOR, 2, b"\0") + record(where[id(up)], SECTOR, 2, b"\x01")
            for c in sorted(f.children.values(), key=lambda c: c.name):
                if c.folder:
                    d += record(where[id(c)], SECTOR, 2, c.name.upper().encode("ascii"))
                else:
                    d += record(c.start, c.size, 0, c.name.upper().encode("ascii") + b";1")
            if len(d) > SECTOR:
                raise DiscError("too many files for the disc's directory")
            self.put(where[id(f)], pad(d))
        order, tables = [self.root], []
        for f in order:                                           # (parents first, by name)
            order += sorted((c for c in f.children.values() if c.folder), key=lambda c: c.name)
        for end in "<>":
            t = b""
            for f in order:
                name = f.name.upper().encode("ascii") or b"\0"
                t += struct.pack(end + "BBIH", len(name), 0, where[id(f)], order.index(f.parent or f) + 1) + name + bytes(len(name) % 2)
            tables.append(t)
        self.put(80, pad(tables[0]))
        self.put(82, pad(tables[1]))
        label = iso_label(self.label)
        long_date = time.strftime("%Y%m%d%H%M%S00", lt).encode() + struct.pack("<b", zone)
        never = b"0" * 16 + b"\0"
        text = lambda s, n: s.encode("ascii").ljust(n)  # noqa: E731
        pvd = (b"\x01CD001\x01\0" + text("", 32) + text(label, 32) + bytes(8) + both32(total) + bytes(32) + both16(1) + both16(1)
               + both16(SECTOR) + both32(len(tables[0])) + struct.pack("<II", 80, 0) + struct.pack(">II", 82, 0)
               + record(where[id(self.root)], SECTOR, 2, b"\0") + text("", 128 * 3) + text("LAZY MIXTAPE MAKER", 128) + text("", 111)
               + long_date + long_date + never + never + b"\x01")
        self.put(16, pad(pvd))
        self.put(17, pad(b"\xffCD001\x01"))

    # -- Blu-ray: UDF 2.50
    def _finish_bluray(self) -> int:
        nodes = list(self.root.walk())
        files, folders = [n for n in nodes if not n.folder], [n for n in nodes if n.folder]
        at, unique = 2, 16
        for n in nodes:
            n.icb = at
            at += 1
            if n is not self.root:
                n.unique = unique
                unique += 1
            if n.folder:
                n.data = at
                at += blocks(len(self._names(n, 0, 1)))
        streams, listing, mapping = at, at + 1, at + 2            # the "system stream": a table of all the above
        at += 3
        if at > self.meta_len:
            raise DiscError("too many files for the disc's directory")
        table = regid(WHO) + struct.pack("<II", 0, unique - 16) + bytes(8)
        table += b"".join(struct.pack("<IIIHH", n.unique, n.parent.icb, n.icb, 1, 1) for n in nodes if n.parent is not None)
        self.align(32)
        table_at = self.next
        self.put(table_at, pad(table))
        self.next += blocks(len(table))
        self.align(32)
        mirror_icb = self.next + 31                               # its entry just before it, itself on a 64 KB border
        mirror = self.next + 32
        end = mirror + self.meta_len
        part_len = end - self.part

        def entry(kind, block, size, ads, long, links, uid, stream=False):
            flags = (1 if long else 0) | 0x20 | (0x2000 if stream else 0)
            icb = struct.pack("<IHHHBB", 0, 4, 0, 1, 0, kind) + bytes(6) + struct.pack("<H", flags)
            may = 0 if kind in (250, 251) else 0x1084 if kind == 5 else 0x14A5
            body = (icb + struct.pack("<IIIHBBIQQQ", 0xFFFFFFFF, 0xFFFFFFFF, may, links, 0, 0, 0, size, size, blocks(size))
                    + stamp(self.when) * 4 + struct.pack("<II", 1, 0) + bytes(32) + regid(WHO)
                    + struct.pack("<QII", uid, 0, len(ads)) + ads)
            assert len(body) + 16 <= SECTOR
            return pad(descriptor(266, block, body, 3))

        d = bytearray(self.meta_len * SECTOR)

        def place(block, data):
            d[block * SECTOR:block * SECTOR + len(data)] = data
        place(0, self._file_set(0, long_ad(SECTOR, self.root.icb, 1), long_ad(SECTOR, streams, 1)))
        place(1, pad(descriptor(8, 1, bytes(496), 3)))
        for n in nodes:
            if n.folder:
                names = self._names(n, n.data, 1)
                place(n.data, names)
                place(n.icb, entry(4, n.icb, len(names), struct.pack("<II", len(names), n.data), False, n.depth_links, n.unique))
            else:
                ads = b"".join(long_ad(size, block, 0) for size, block in self._extents(n))
                # (some writers mark the films as "real-time files", 249: nothing needs it, and 7-Zip then refuses the image)
                place(n.icb, entry(5, n.icb, n.size, ads, True, 1, n.unique))
        top = Node("", True, icb=streams)
        top.children["map"] = Node("*UDF Unique ID Mapping Data", False, top, icb=mapping)
        names = self._names(top, listing, 1)
        place(listing, names)
        place(streams, entry(13, streams, len(names), struct.pack("<II", len(names), listing), False, 1, 0))
        place(mapping, entry(5, mapping, len(table), long_ad(len(table), table_at - self.part, 0), True, 1, 0, stream=True))
        for where, icb_at, kind in ((self.meta, self.part, 250), (mirror, mirror_icb, 251)):
            self.put(where, bytes(d))
            size = self.meta_len * SECTOR
            self.put(icb_at, entry(kind, icb_at - self.part, size, struct.pack("<II", size, where - self.part), False, 0, 0))
        maps = struct.pack("<BBHH", 1, 6, 1, 0) + b"\x02\x40\0\0" + regid("*UDF Metadata Partition", self.udf) + struct.pack(
            "<HHIIIIHB", 1, 0, 0, mirror_icb - self.part, 0xFFFFFFFF, 32, 32, 1) + bytes(5)
        contents = long_ad(SECTOR, 0, 1)
        spare = end + 32
        for first in (32, spare):
            self.put(first, self._sequence(first, part_len, maps, contents, (64, 16)))
        self.put(64, self._integrity(64, [part_len, self.meta_len], len(files), len(folders), unique))
        total = end + 288
        for k in (256, end + 31, total - 1):
            self.put(k, self._anchor(k, (32, 16), (spare, 16)))
        for k, name in enumerate((b"BEA01", b"NSR03", b"TEA01")):
            self.put(16 + k, pad(b"\0" + name + b"\x01"))
        return total * SECTOR


class FileInImage:
    """A file being written into an image."""

    def __init__(self, image: DiscImage, node: Node):
        self.image, self.node, self.sector = image, node, node.start

    def write(self, data) -> None:
        self.image.out.write(data)
        self.node.size += len(data)

    def back(self) -> None:
        """Carry on writing at the end (after image.put or get)."""
        self.image.out.seek(self.node.start * SECTOR + self.node.size)

    def close(self) -> Node:
        n = self.node
        if n.size % SECTOR:
            self.image.out.write(bytes(-n.size % SECTOR))
        self.image.next = n.start + blocks(n.size)
        self.image._writer = None
        return n


def iso_label(text: str) -> str:
    """A disc name in the letters every player can show: A-Z, 0-9 and _."""
    import unicodedata
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    t = "".join(c if c.isalnum() else "_" for c in t).strip("_")
    while "__" in t:
        t = t.replace("__", "_")
    return t[:32] or "MIXTAPE"
