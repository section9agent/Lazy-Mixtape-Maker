"""MilkDrop browser: thousands of presets as pictures. They're downloaded and drawn as they come into view; click one to watch it
move, and add the ones you like to your visuals. Other places with presets can be added too (repositories, see milk_repos.py).
Or import .milk files from this computer."""
from __future__ import annotations

import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QRect, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from .. import milk_repos, milkdrop
from ..video import AudioTexture
from ..visuals import Shader, ShaderError, ShaderLibrary
from .fit import FitImage
from .lazy import on_screen
from .tasks import TaskMixin
from .workers import FrameWorker, ThumbWorker

ALL = "__all__"
PIC, CELL = QSize(192, 108), QSize(208, 152)
PRESET, STATE = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1


def import_milk_files(parent, shaders: ShaderLibrary) -> list[Shader]:
    """Ask for .milk files and add them; returns the visuals added."""
    d = str(QSettings().value("last_milk_dir", ""))
    paths, _ = QFileDialog.getOpenFileNames(parent, "Import MilkDrop presets", d, "MilkDrop presets (*.milk);;All files (*)")
    if not paths:
        return []
    QSettings().setValue("last_milk_dir", str(Path(paths[0]).parent))
    added, bad = [], []
    for p in paths:
        try:
            added.append(shaders.add_milk(Path(p)))
        except (ShaderError, OSError, UnicodeError) as e:
            bad.append(f"{Path(p).name}: {e}")
    if bad and parent is not None:
        QMessageBox.warning(parent, "Lazy Mixtape Maker", "Some files weren't added:\n\n" + "\n".join(bad[:12]))
    return added


class Texts(QObject):
    """Reads presets (which may mean downloading them) without holding up the window."""
    got = Signal(object, str)                 # the preset, its text
    failed = Signal(object, str)              # the preset, why

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = ThreadPoolExecutor(6, thread_name_prefix="milk")
        self.asked: set = set()
        self.closed = False

    def ask(self, p) -> None:
        if p in self.asked or self.closed:
            return
        self.asked.add(p)
        self.pool.submit(self._read, p)

    def _read(self, p):
        if self.closed:
            return
        try:
            text, why = p.read_text(encoding="utf-8", errors="replace"), ""
            if isinstance(p, milkdrop.InPack):
                p.pictures(text)                           # (its own pictures have to be there before it's drawn)
        except Exception as e:  # noqa: BLE001
            text, why = "", str(e) or type(e).__name__
        if not self.closed:
            self.failed.emit(p, why) if why else self.got.emit(p, text)

    def close(self):
        self.closed = True
        self.pool.shutdown(wait=True, cancel_futures=True)


class Presets(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list = []
        self.pics: OrderedDict = OrderedDict()             # preset: its picture, or why there is none
        self.have: set = set()                             # names that are in the library

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):              # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        p = self.rows[i.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return milkdrop.preset_name(p)
        if role == Qt.ItemDataRole.ToolTipRole:
            return p.stem
        if role == Qt.ItemDataRole.DecorationRole:
            return self.pics.get(p)
        if role == PRESET:
            return p
        if role == STATE:
            return milkdrop.preset_name(p) in self.have
        if role == Qt.ItemDataRole.SizeHintRole:
            return CELL
        return None

    def set_pic(self, p, pic):
        self.pics[p] = pic
        self.pics.move_to_end(p)
        while len(self.pics) > 1200:
            self.pics.popitem(last=False)


class Card(QStyledItemDelegate):
    def sizeHint(self, *_):                                # noqa: N802
        return CELL

    def paint(self, p: QPainter, o, i):
        r = QRect(o.rect.x() + 8, o.rect.y() + 6, PIC.width(), PIC.height())
        on = bool(o.state & QStyle.StateFlag.State_Selected)
        if on:
            p.fillRect(r.adjusted(-4, -4, 4, 4), QColor("#ff5c7a"))
        p.fillRect(r, QColor("#14161c"))
        pic = i.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(pic, QPixmap):
            p.drawPixmap(r, pic)
        else:
            p.setPen(QColor("#6d7585"))
            p.drawText(r.adjusted(8, 4, -8, -4), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, pic or "…")
        if i.data(STATE):
            tag = QRect(r.right() - 62, r.bottom() - 21, 58, 18)
            p.fillRect(tag, QColor("#19c8d8")); p.setPen(QColor("#141029"))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, "Added")
        p.setPen(QColor("#ffffff" if on else "#c3c9d5"))
        under = QRect(r.x(), r.bottom() + 6, r.width(), 20)
        p.drawText(under, Qt.AlignmentFlag.AlignVCenter, QFontMetrics(o.font).elidedText(i.data(), Qt.TextElideMode.ElideRight, r.width()))


class AddRepository(QDialog):
    """Asks for a link."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add repository")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        say = QLabel("Paste a link to a place with MilkDrop presets (.milk files, or .zip files of them):")
        say.setWordWrap(True)
        lay.addWidget(say)
        self.link = QLineEdit()
        self.link.setPlaceholderText("https://…")
        self.link.setClearButtonEnabled(True)
        lay.addWidget(self.link)
        note = QLabel("This can be a GitHub or GitLab project, an archive.org item, a web page or folder that links to the files, "
                      "or a link straight to a .zip. Nothing goes into your visuals until you pick it.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#8b93a1")
        lay.addWidget(note)
        row = QHBoxLayout()
        self.b_zip = QPushButton("Zip on this computer…")
        self.b_zip.setAutoDefault(False)
        self.b_zip.clicked.connect(self._zip)
        row.addWidget(self.b_zip)
        row.addStretch(1)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.b_ok = self.box.button(QDialogButtonBox.StandardButton.Ok)
        self.b_ok.setText("Add")
        self.b_ok.setEnabled(False)
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        self.link.textChanged.connect(lambda t: self.b_ok.setEnabled(bool(t.strip())))
        row.addWidget(self.box)
        lay.addLayout(row)

    def _zip(self):
        p, _ = QFileDialog.getOpenFileName(self, "A zip of MilkDrop presets", str(QSettings().value("last_milk_dir", "")), "Zip files (*.zip)")
        if p:
            QSettings().setValue("last_milk_dir", str(Path(p).parent))
            self.link.setText(p)
            self.accept()


class PickZips(QDialog):
    """A page with several zip files: which ones?"""

    def __init__(self, found, parent=None):
        super().__init__(parent)
        self.found = found
        self.setWindowTitle("Add repository")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        n = len(found.files)
        say = QLabel(f"<b>{len(found.zips)} zip files</b> are there" + (f", and {n:,} presets on their own" if n else "")
                     + ". Which zips should be downloaded? You choose the presets afterwards.")
        say.setWordWrap(True)
        lay.addWidget(say)
        inside = QWidget()
        col = QVBoxLayout(inside)
        self.ticks = [QCheckBox(name.replace("&", "&&")) for name, _u in found.zips]
        for c in self.ticks:
            c.toggled.connect(lambda _: self._able())
            col.addWidget(c)
        col.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inside)
        lay.addWidget(area, 1)
        row = QHBoxLayout()
        for text, on in (("Tick all", True), ("Tick none", False)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, on=on: [c.setChecked(on) for c in self.ticks])
            row.addWidget(b)
        row.addStretch(1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.b_ok = box.button(QDialogButtonBox.StandardButton.Ok)
        self.b_ok.setText("Continue")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        row.addWidget(box)
        lay.addLayout(row)
        self._able()

    def _able(self):
        self.b_ok.setEnabled(bool(self.found.files or self.chosen()))

    def chosen(self) -> list:
        return [z for z, c in zip(self.found.zips, self.ticks) if c.isChecked()]


class MilkBrowser(TaskMixin, QDialog):
    def __init__(self, shaders: ShaderLibrary, parent=None):
        super().__init__(parent)
        self.shaders = shaders
        self.added: list[Shader] = []
        self.worker: FrameWorker | None = None
        self.thumbs: ThumbWorker | None = None
        self.texts = Texts(self)
        self.texts.got.connect(self._got)
        self.texts.failed.connect(self._failed)
        self._text: dict = {}                              # presets that have been read (while the window is open)
        self._drawing: dict = {}                           # {id of the visual being drawn: its preset}
        self._to_add: list = []
        self._watch = None
        self._audio = AudioTexture(None)
        self._t0 = time.monotonic()
        self.setWindowTitle("MilkDrop presets")
        self.resize(1180, 720)
        lay = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        self.head.setOpenExternalLinks(True)
        top = QHBoxLayout()
        self.source = QComboBox()
        self.source.setToolTip("Where the presets come from")
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(28)
        self.b_repo = QPushButton("Add repository…")
        self.b_repo.setToolTip("Look through presets from another place: a link to a site or a zip.")
        self.b_again = QPushButton("Check for changes")
        self.b_again.setToolTip("Look at this repository's link again, for presets that are new.")
        self.b_drop = QPushButton("Remove repository")
        self.b_drop.setToolTip("Takes it out of this list. What you've added to your visuals stays.")
        for b in (self.b_repo, self.b_again, self.b_drop):
            b.setAutoDefault(False)
        top.addWidget(self.source, 1)
        top.addWidget(self.b_repo)
        top.addWidget(self.b_again)
        top.addWidget(self.b_drop)
        lay.addLayout(top)
        lay.addWidget(self.head)
        if not milkdrop.available():
            note = QLabel("MilkDrop isn't available on this computer, so presets can't be shown or drawn (they'd be "
                          "replaced by a built-in visual). " + milkdrop.why_unavailable()[:240])
            note.setWordWrap(True)
            note.setStyleSheet("color:#ffb454")
            lay.addWidget(note)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search names and authors…")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        body = QHBoxLayout()
        self.cats = QListWidget()
        self.cats.setFixedWidth(160)
        body.addWidget(self.cats)
        self.model = Presets(self)
        self.items = QListView()
        self.items.setModel(self.model)
        self.items.setItemDelegate(Card(self.items))
        self.items.setViewMode(QListView.ViewMode.IconMode)
        self.items.setResizeMode(QListView.ResizeMode.Adjust)
        self.items.setMovement(QListView.Movement.Static)
        self.items.setUniformItemSizes(True)
        self.items.setGridSize(CELL)
        self.items.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.items.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.items.verticalScrollBar().setSingleStep(40)
        body.addWidget(self.items, 1)
        right = QVBoxLayout()
        self.screen = FitImage(QSize(260, 146))
        self.screen.setMaximumSize(QSize(340, 192))
        self.screen.setText("Click a preset to watch it move")
        right.addWidget(self.screen, 1)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setMaximumWidth(340)
        self.info.setStyleSheet("color:#8b93a1")
        right.addWidget(self.info)
        right.addStretch(1)
        body.addLayout(right)
        lay.addLayout(body, 1)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add to my visuals")
        self.b_add.setToolTip("Add the selected presets (Ctrl/Shift-click to pick several, Ctrl+A for all that are shown).")
        self.b_import = QPushButton("Import .milk files…")
        self.b_pack = QPushButton()
        self.b_close = QPushButton("Close")
        for b in (self.b_import, self.b_pack, self.b_close):
            b.setAutoDefault(False)
        self.status = QLabel()
        self.status.setStyleSheet("color:#8b93a1")
        row.addWidget(self.b_add)
        row.addWidget(self.b_import)
        row.addWidget(self.b_pack)
        row.addWidget(self.status, 1)
        row.addWidget(self.b_close)
        lay.addLayout(row)

        self._debounce = QTimer(self, singleShot=True, interval=250, timeout=self.refill)
        self._settle = QTimer(self, singleShot=True, interval=90, timeout=self._pump)
        self.search.textChanged.connect(lambda _: self._debounce.start())
        self.cats.currentRowChanged.connect(lambda _: self.refill())
        self.items.selectionModel().currentChanged.connect(lambda *_: self._pick())
        self.items.verticalScrollBar().valueChanged.connect(lambda _: self._settle.start())
        self.items.doubleClicked.connect(lambda _: self.add_selected())
        self.b_add.clicked.connect(self.add_selected)
        self.b_import.clicked.connect(self.import_files)
        self.b_pack.clicked.connect(self.whole_pack)
        self.b_close.clicked.connect(self.reject)
        self.b_repo.clicked.connect(self.add_repo)
        self.b_again.clicked.connect(self.check_repo)
        self.b_drop.clicked.connect(self.drop_repo)
        self.source.currentIndexChanged.connect(lambda _: self._switch())
        self.timer = QTimer(self, interval=40, timeout=self._tick)
        self._mark_added()
        self._sources()

    def statusBar(self):                                   # noqa: N802 (TaskMixin says things there)
        return self

    def showMessage(self, text, _ms=0):                    # noqa: N802
        self.status.setText(text)

    # ------------------------------------------------------------ the lists
    def _sources(self, show: str = ""):
        """Fill the list of places, and show one (a repository's id; "": the pack)."""
        self.repos = {r["id"]: r for r in milk_repos.all_repos()}
        self.source.blockSignals(True)
        self.source.clear()
        self.source.addItem("Cream of the Crop (the big pack)", "")
        for i, r in self.repos.items():
            self.source.addItem(f"{r['name']} ({len(r['files']):,})", i)
            self.source.setItemData(self.source.count() - 1, r["url"], Qt.ItemDataRole.ToolTipRole)
        self.source.setCurrentIndex(max(0, self.source.findData(show)))
        self.source.blockSignals(False)
        self._switch()

    def repo(self) -> dict | None:
        """The repository that's shown (None: the pack)."""
        return self.repos.get(self.source.currentData())

    def _switch(self):
        self.cats.blockSignals(True)
        self.cats.setCurrentRow(0)
        self.cats.blockSignals(False)
        self.load()

    def load(self):
        repo = self.repo()
        self.b_again.setVisible(repo is not None)
        self.b_drop.setVisible(repo is not None)
        if repo is not None:
            self._all = milk_repos.browse(repo)
            n = len(repo["files"])
            where = f'<a style="color:#19c8d8" href="{escape(repo["url"])}">{escape(repo["url"])}</a>' if "://" in repo["url"] else escape(repo["url"])
            self.head.setText(f"<b>{n:,} preset{'s' if n != 1 else ''}</b> from {where}. Double-click one to add it to your visuals.")
            self.b_pack.setVisible(False)
        else:
            self._all = milkdrop.browse()
            n = sum(len(v) for v in self._all.values())
            own = milkdrop.own_pack()
            online = milkdrop.pack_dir() is None
            self.head.setText(f"<b>{n:,} MilkDrop presets</b> from the Cream of the Crop pack. " + (
                "They're downloaded as you look at them. Double-click one to add it to your visuals." if online
                else "They're all on this computer. Double-click one to add it to your visuals."))
            self.b_pack.setText("Download them all…" if online else "Remove the download")
            self.b_pack.setVisible(online or milkdrop.pack_dir() == own)
            self.b_pack.setToolTip("About 32 MB. Then you can look through them without internet, too." if online
                                   else "Frees about 32 MB. What you've added to your visuals stays.")
        keep = self.cats.currentRow()
        self.cats.blockSignals(True)
        self.cats.clear()
        for name, c, k in [("All", ALL, n)] + [(c, c, len(ps)) for c, ps in self._all.items()]:
            it = QListWidgetItem(f"{name} ({k:,})")
            it.setToolTip(name)
            it.setData(Qt.ItemDataRole.UserRole, c)
            self.cats.addItem(it)
        self.cats.setCurrentRow(max(0, min(keep, self.cats.count() - 1)))
        self.cats.blockSignals(False)
        self.refill()

    def refill(self):
        self._debounce.stop()                                  # (a search still waiting would wipe a newer message)
        cur = self.cats.currentItem()
        cat = cur.data(Qt.ItemDataRole.UserRole) if cur else ALL
        words = [w for w in self.search.text().lower().split() if w]
        rows = [p for c, ps in self._all.items() if cat in (ALL, c) for p in ps if all(w in p.stem.lower() for w in words)]
        self.model.show(rows)
        self.items.scrollToTop()
        self.status.setText(f"{len(rows):,} shown")
        self._settle.start()

    def _mark_added(self):
        self.model.have = {s.name for s in self.shaders.all() if s.is_milk}

    def _selected(self) -> list:
        return [i.data(PRESET) for i in sorted(self.items.selectedIndexes(), key=lambda i: i.row())]

    # ------------------------------------------------------------ pictures: for what's in view, nearest the top first
    def _in_view(self) -> list:
        v = self.items.viewport().rect()
        if not self.model.rows or not on_screen(self):
            return []
        across = max(1, v.width() // CELL.width())
        first = max(0, self.items.verticalScrollBar().value() // CELL.height()) * across
        return self.model.rows[first:first + across * (v.height() // CELL.height() + 2)]

    def _pump(self):
        """Keep a few on their way. (Not everything that was scrolled past: only what can be seen now.)"""
        if not milkdrop.available() or self.texts.closed:
            return
        want = [p for p in self._in_view() if p not in self.model.pics]
        waiting = set(self._drawing.values())
        for p in want:
            if p not in self._text:
                if len(self.texts.asked) < 12:
                    self.texts.ask(p)
            elif p not in waiting and len(self._drawing) < 3:
                sh = self._shader(p)
                if self.thumbs is None:
                    self.thumbs = ThumbWorker(self)
                    self.thumbs.ready.connect(self._drawn)
                    self.thumbs.missed.connect(lambda i: self._drawn(i, None))
                    self.thumbs.unavailable.connect(lambda m: self.status.setText("Pictures need OpenGL 3.3: " + m[:120]))
                    self.thumbs.start()
                self._drawing[sh.id] = p
                waiting.add(p)
                self.thumbs.request(sh)

    def _shader(self, p) -> Shader:
        return Shader(id=f"browse:{p}", name=milkdrop.preset_name(p), source=self._text[p], kind="milkdrop")

    def _show_pic(self, p, pic):
        self.model.set_pic(p, pic)
        self.items.viewport().update()

    def _drawn(self, sid, img):
        p = self._drawing.pop(sid, None)
        if p is not None:
            self._show_pic(p, "No picture" if img is None else QPixmap.fromImage(img).scaled(
                PIC, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self._pump()

    def _got(self, p, text):
        self.texts.asked.discard(p)
        self._text[p] = text
        if p == self._watch:
            self._play(p)
        if p in self._to_add:
            self._add_ready()
        self._pump()

    def _failed(self, p, why):
        self.texts.asked.discard(p)
        self._show_pic(p, why)
        if p == self._watch:
            self.screen.setText(why)
        if p in self._to_add:
            self._to_add.remove(p)
            self.status.setText(f"{milkdrop.preset_name(p)}: {why}")

    def resizeEvent(self, e):                              # noqa: N802
        super().resizeEvent(e)
        self._settle.start()

    # ------------------------------------------------------------ adding
    def add_selected(self):
        self._to_add += [p for p in self._selected() if p not in self._to_add]
        for p in self._to_add:
            if p not in self._text:
                if isinstance(p, milkdrop.Online) and not p.here():
                    self.texts.ask(p)
                    self.status.setText("Downloading…")
                else:
                    try:
                        self._text[p] = p.read_text(encoding="utf-8", errors="replace")
                    except OSError as e:
                        self._to_add.remove(p)
                        self.status.setText(f"{p.name}: {e}")
                        break
        self._add_ready()

    def _add_ready(self):
        got = []
        for p in [p for p in self._to_add if p in self._text]:
            self._to_add.remove(p)
            try:
                got.append(self.shaders.add_milk(p, energy=milkdrop.energy_for(milkdrop.category_of(p))))
            except (ShaderError, OSError) as e:
                self.status.setText(f"{p.name}: {e}")
        self.added += got
        if got:
            self.status.setText(f"Added {len(got)} to your visuals" if len(got) > 1 else f"Added “{got[0].name}”")
            self._mark_added()
            self.items.viewport().update()

    def import_files(self):
        got = import_milk_files(self, self.shaders)
        self.added += got
        if got:
            self.status.setText(f"Imported {len(got)} preset{'s' if len(got) != 1 else ''}")

    # ------------------------------------------------------------ repositories
    def add_repo(self):
        d = AddRepository(self)
        if d.exec():
            self.look_at(d.link.text())

    def look_at(self, link: str):
        self.run_task("Looking at the link…", lambda say, stop: milk_repos.look(link, say, stop), self._looked)

    def _looked(self, found):
        zips = found.zips
        if len(zips) + bool(found.files) > 1:
            d = PickZips(found, self)
            if not d.exec():
                return
            zips = d.chosen()
        self.run_task("Getting the presets…", lambda say, stop: milk_repos.build(found, zips, say, stop), self._built)

    def _built(self, repo):
        self._forget(repo["id"])
        self._sources(repo["id"])
        n, new = len(repo["files"]), sum(repo["other"].get(k, 0) for k in (".milk2", ".milk3"))
        self.status.setText(f"Found {n:,} preset{'s' if n != 1 else ''}. Pick the ones you want."
                            + (f" ({new:,} for MilkDrop 3 left out: the app can't draw those.)" if new else ""))

    def check_repo(self):
        repo = self.repo()
        had = {r[0] for r in repo["files"]}

        def done(new):
            self._built(new)
            n = len({r[0] for r in new["files"]} - had)
            self.status.setText(f"{n:,} new preset{'s' if n != 1 else ''}" if n else "Nothing new there")
        self.run_task("Looking at the link…", lambda say, stop: milk_repos.update(repo, say, stop), done)

    def drop_repo(self):
        repo = self.repo()
        if QMessageBox.question(self, "Lazy Mixtape Maker", f"Remove “{repo['name']}” from the list?\n\nThe presets you added "
                                "from it stay in your visuals.") != QMessageBox.StandardButton.Yes:
            return
        self._forget(repo["id"])
        milk_repos.remove(repo["id"])
        self._sources()

    def _forget(self, rid: str):
        """What was read and drawn from a repository, before it changes."""
        self._to_add = [p for p in self._to_add if getattr(p, "src", "") != rid]
        for d in (self._text, self.model.pics):
            for p in [p for p in d if getattr(p, "src", "") == rid]:
                del d[p]

    def whole_pack(self):
        if milkdrop.pack_dir() is None:
            self.run_task("Downloading the presets…", milkdrop.get_pack, lambda _: self.load())
        else:
            milkdrop.drop_pack()
            self.load()

    # ------------------------------------------------------------ live preview
    def _pick(self):
        i = self.items.currentIndex()
        if not i.isValid():
            return
        p = self._watch = i.data(PRESET)
        cat = milkdrop.category_of(p)
        self.info.setText(f"{escape(p.stem)}<br>{escape(cat) + ' · ' if cat else ''}suits {dict(calm='calm', mid='medium', high='intense')[milkdrop.energy_for(cat)]} songs")
        if p in self._text:
            self._play(p)
        else:
            self._sh = None
            self.screen.setText("Loading…")
            self.texts.ask(p)

    def _play(self, p):
        if not milkdrop.available():
            return
        self._sh = self._shader(p)
        if self.worker is None:
            self.worker = FrameWorker(480, 270, self)
            self.worker.frame.connect(self._frame)
            self.worker.unavailable.connect(lambda m: self.screen.setText("Live preview needs OpenGL 3.3.\n" + m[:200]))
            self.worker.failed.connect(lambda m, _t: self.screen.setText("Couldn't draw this preset:\n" + m[-300:]))
            self.worker.start()
        self._t0 = time.monotonic()
        self.timer.start()
        self._tick()

    def _tick(self):
        sh = getattr(self, "_sh", None)
        if sh is None or self.worker is None or not on_screen(self):
            return
        t = time.monotonic() - self._t0
        audio = self._audio

        def job(r):
            r.audio = audio
            r.draw_shader(sh, t, 0, 0)
            return r.composite(0.0)
        self.worker.submit(job, sh.id)

    def _frame(self, img, tag):
        sh = getattr(self, "_sh", None)
        if sh is not None and tag == sh.id:
            self.screen.setPixmap(QPixmap.fromImage(img))

    def done(self, r):
        if self.task is not None:                          # (the download has a Cancel of its own)
            return
        self.timer.stop()
        self._settle.stop()
        self.texts.close()
        for w in (self.worker, self.thumbs):
            if w is not None:
                w.stop()
                w.wait(5000)
        self.worker = self.thumbs = None
        super().done(r)
