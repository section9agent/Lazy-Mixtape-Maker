"""Exporting the mix as a video: first what kind (a file, a DVD or a Blu-ray), then, for a disc, its menu and its image."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListView, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QSizePolicy,
                               QSlider, QSpacerItem, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import audio_io, project
from ..disc import author, menus
from ..songclock import SongClock
from ..visuals import BUILTIN, visual_label
from .fit import scrollable
from .lazy import on_screen
from .workers import FrameWorker

APP = "Lazy Mixtape Maker"
NOTE = "color:#8b93a1"
PICTURES = "Pictures and videos (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.mov *.mkv *.webm *.avi *.m4v)"
SOUNDS = "Music (*.mp3 *.wav *.flac *.m4a *.ogg *.aac *.wma *.aiff)"


class VideoKindDialog(QDialog):
    """"Export video": what should it be?"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export video")
        self.kind: str | None = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<h3>What would you like to make?</h3>"))
        row = QHBoxLayout()
        for kind, icon, name, about in (("mp4", "▣", "Video file", "An MP4 to watch anywhere or upload"),
                                        ("dvd", "◉", "DVD", "A disc image with a menu and a chapter for every song"),
                                        ("bluray", "◎", "Blu-ray", "The same in high definition")):
            b = QToolButton()
            b.setObjectName(kind)
            b.setMinimumSize(210, 170)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            v = QVBoxLayout(b)
            v.setContentsMargins(14, 14, 14, 14)
            for text, css in ((icon, "font-size: 46px"), (name, "font-size: 18px; font-weight: 700"), (about, "font-size: 12px; font-weight: 400; color: #b9c0cd")):
                lb = QLabel(text)
                lb.setStyleSheet(css + "; background: transparent")
                lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lb.setWordWrap(True)
                lb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                v.addWidget(lb)
            b.setAccessibleName(f"{name}: {about}")
            b.clicked.connect(lambda _=False, k=kind: self._choose(k))
            row.addWidget(b)
        lay.addLayout(row)
        end = QHBoxLayout()
        end.addStretch(1)
        c = QPushButton("Cancel")
        c.setAutoDefault(False)
        c.clicked.connect(self.reject)
        end.addWidget(c)
        lay.addLayout(end)

    def _choose(self, kind: str):
        self.kind = kind
        self.accept()


def fmt_length(s: float) -> str:
    s = int(round(s))
    return f"{s // 3600} h {s // 60 % 60:02d} min" if s >= 3600 else f"{s // 60} min {s % 60:02d} s"


class MenuPreview(QWidget):
    """The disc's menu as it'll be, moving, to be tried with the mouse or the arrow keys."""
    SHAPE = 16 / 9

    def __init__(self, songs, name: str, shader_for, covers, bpm: float = 120.0, parent=None):
        """shader_for(choice) -> the visual behind "From the Mix"; covers() -> the songs' cover files (asked for on the drawing thread)."""
        super().__init__(parent)
        self.songs, self.name, self.shader_for, self.covers, self.bpm = songs, name, shader_for, covers, bpm
        self.setMinimumSize(384, 216)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Try it: point and click, or use the arrow keys and Enter")
        self.choice: menus.Choice | None = None
        self.menu: menus.Menu | None = None
        self.page, self.on, self.down = 0, 0, False
        self._bg = QImage()
        self._layers: dict = {}
        self._text, self._until = "", 0.0
        self._t0 = time.monotonic()
        self._back = None                                   # (its key, author.Backdrop): only touched on the drawing thread
        self.worker: FrameWorker | None = None
        self.timer = QTimer(self, interval=40, timeout=self._tick)
        self.timer.start()

    def sizeHint(self):                                     # noqa: N802
        return QSize(720, 405)

    # -- what's shown
    def show_choice(self, c: menus.Choice) -> None:
        style = self.choice.style if self.choice else None
        self.choice = menus.Choice.from_dict(c.to_dict())
        self.menu = menus.Menu(self.choice, self.songs, self.name)
        self._layers.clear()
        if style != c.style:
            self._bg = QImage(str(menus.assets() / "thumbs" / f"{c.style}.jpg")) if self.worker is None else self._bg
            self._t0 = time.monotonic()
        self.page = min(self.page, len(self.menu.pages) - 1)
        self.on = min(self.on, len(self.menu.pages[self.page].items) - 1)
        self.update()

    def go(self, page: int, on: int = 0) -> None:
        if self.menu:
            self.page = max(0, min(page, len(self.menu.pages) - 1))
            self.on = max(0, min(on, len(self.menu.pages[self.page].items) - 1))
            self.update()

    def _area(self) -> QRectF:
        w = min(self.width(), self.height() * self.SHAPE)
        h = w / self.SHAPE
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _layer(self, key, draw) -> QImage:
        a = self._area()
        k = self.devicePixelRatioF()
        w, h = max(2, round(a.width() * k)), max(2, round(a.height() * k))
        key = (*key, w, h)
        got = self._layers.get(key)
        if got is None:
            if len(self._layers) > 60:
                self._layers.clear()
            got = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
            got.fill(0)
            p = QPainter(got)
            p.scale(w / menus.W, h / menus.H)
            draw(p)
            p.end()
            self._layers[key] = got
        return got

    def paintEvent(self, _e):                               # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#08080b"))
        if self.menu is None:
            return
        a, m = self._area(), self.menu
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if not self._bg.isNull():
            p.drawImage(a, self._bg)
        p.drawImage(a, self._layer(("static",), m.static))

        def items(q):
            m.heading(q, self.page)
            for k in range(len(m.pages[self.page].items)):
                m.item(q, self.page, k, "normal" if k != self.on else "pressed" if self.down else "chosen")
        p.drawImage(a, self._layer((self.page, self.on, self.down), items))
        if self._text and time.monotonic() < self._until:
            f = QFont(self.font())
            f.setPixelSize(max(12, int(a.height() / 24)))
            f.setBold(True)
            p.setFont(f)
            r = p.fontMetrics().boundingRect(self._text).adjusted(-16, -8, 16, 8)
            r.moveCenter(a.center().toPoint())
            r.moveBottom(int(a.bottom() - a.height() * .04))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 205))
            p.drawRoundedRect(r, 9, 9)
            p.setPen(QColor("#ffffff"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._text)

    def resizeEvent(self, e):                               # noqa: N802
        self._layers.clear()
        super().resizeEvent(e)

    # -- the moving background
    def _tick(self):
        if self.choice is None or not on_screen(self):
            return
        if self._text and time.monotonic() >= self._until:
            self._text = ""
            self.update()
        if self.worker is None:
            self.worker = FrameWorker(640, 360, self)
            self.worker.frame.connect(self._frame)
            self.worker.start()
        c, t, songs = self.choice, time.monotonic() - self._t0, len(self.songs)

        def job(r):
            try:
                changed = str(Path(c.picture).stat().st_mtime) if c.style == "own" and c.picture else ""
            except OSError:
                changed = ""
            key = (id(r), c.style, c.picture if c.style == "own" else "", changed, c.visual if c.style == "visuals" else "")
            if self._back is None or self._back[0] != key:
                if self._back is not None:
                    self._back[1].close()
                kind = menus.STYLES[c.style].backdrop
                self._back = (key, author.Backdrop(c, (640, 360), 30.0, 600, None, songs, self.shader_for(c) if kind == "visual" else None,
                                                   SongClock.plain(self.bpm) if kind == "visual" else None, self.covers() if kind == "covers" else None, r))
                r.reset_state()
            return self._back[1].at(t, int(t * 30))[::-1].tobytes()
        self.worker.submit(job, c.style)

    def _frame(self, img, style):
        if self.choice is not None and style == self.choice.style:
            self._bg = img
            self.update()

    def stop(self):
        self.timer.stop()
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
            self.worker = None
        if self._back is not None:
            self._back[1].close()
            self._back = None

    # -- trying it
    def _at(self, pos) -> int | None:
        a = self._area()
        x, y = (pos.x() - a.left()) / a.width() * menus.W, (pos.y() - a.top()) / a.height() * menus.H
        for k in range(len(self.menu.pages[self.page].items)) if self.menu else ():
            x1, y1, x2, y2 = self.menu.button_box(self.page, k)
            if x1 <= x <= x2 and y1 <= y <= y2:
                return k
        return None

    def mouseMoveEvent(self, e):                            # noqa: N802
        k = self._at(e.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if k is not None else Qt.CursorShape.ArrowCursor)
        if k is not None and k != self.on:
            self.on = k
            self.update()

    def mousePressEvent(self, e):                           # noqa: N802
        self.setFocus()
        k = self._at(e.position())
        if k is not None:
            self.on, self.down = k, True
            self.update()

    def mouseReleaseEvent(self, e):                         # noqa: N802
        if self.down:
            self.down = False
            if self._at(e.position()) == self.on:
                self.press()
            self.update()

    def keyPressEvent(self, e):                             # noqa: N802
        way = {Qt.Key.Key_Up: 0, Qt.Key.Key_Down: 1, Qt.Key.Key_Left: 2, Qt.Key.Key_Right: 3}.get(e.key())
        if way is not None and self.menu:
            self.on = self.menu.pages[self.page].items[self.on].links[way]
            self.update()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.menu:
            self.press()
        else:
            super().keyPressEvent(e)

    def press(self) -> None:
        """Do what the chosen item does."""
        it = self.menu.pages[self.page].items[self.on]
        if it.kind == "play":
            self.flash("▶  The whole mix plays from the start")
        elif it.kind == "song":
            self.flash(f"▶  The mix plays from song {it.to + 1}: {it.text}")
        elif it.kind == "songs":
            self.go(1)
        else:
            self.go(it.to, 1 if it.to == 0 else 0)

    def flash(self, text: str) -> None:
        self._text, self._until = text, time.monotonic() + 2.6
        self.update()


class StyleList(QListWidget):
    """The menu styles as small pictures, in one or two columns, with a heading over every group."""
    CELL = QSize(206, 140)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(36)
        self.setIconSize(QSize(192, 108))
        self.setSpacing(0)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.columns = 0

    def add_heading(self, text: str) -> None:
        it = QListWidgetItem(text)
        it.setFlags(Qt.ItemFlag.NoItemFlags)
        f = QFont(self.font())
        f.setBold(True)
        it.setFont(f)
        it.setForeground(QColor("#c9cfdb"))
        it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.addItem(it)

    def add_style(self, st: menus.Style) -> None:
        it = QListWidgetItem(QIcon(QPixmap(str(menus.assets() / "thumbs" / f"{st.key}.jpg"))), st.name)
        it.setData(Qt.ItemDataRole.UserRole, st.key)
        it.setToolTip(st.about)
        it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        it.setSizeHint(self.CELL)
        self.addItem(it)

    def set_columns(self, n: int) -> None:
        if n == self.columns:
            return
        self.columns = n
        w = n * self.CELL.width()
        self.setFixedWidth(w + self.verticalScrollBar().sizeHint().width() + 2 * self.frameWidth() + 3)
        for it in self._headings():
            it.setSizeHint(QSize(w, 30))
        self.doItemsLayout()
        if self.currentItem():
            self.scrollToItem(self.currentItem(), QListView.ScrollHint.PositionAtCenter)

    def _headings(self) -> list[QListWidgetItem]:
        return [self.item(k) for k in range(self.count()) if not self.item(k).data(Qt.ItemDataRole.UserRole)]

    def select(self, key: str) -> None:
        for k in range(self.count()):
            if self.item(k).data(Qt.ItemDataRole.UserRole) == key:
                self.setCurrentRow(k)

    def show_group(self, name: str) -> None:
        for it in self._headings():
            if it.text() == name:
                self.scrollToItem(it, QListView.ScrollHint.PositionAtTop)

    def group_at_top(self) -> str:
        """The group that most of what can be seen belongs to."""
        name = ""
        for it in self._headings():
            if not name or self.visualItemRect(it).top() < self.viewport().height() * .4:
                name = it.text()
        return name


class DiscDialog(QDialog):
    """Two screens: the menu, and the disc image."""

    def __init__(self, main, kind: str):
        super().__init__(main)
        self.main, self.kind = main, kind
        st = main.state
        self.state = st
        self.setWindowTitle(f"Make a {author.KINDS[kind]}")
        from ..cue import tracklist
        self.rows = tracklist(st.plan, st.lib)
        self.seconds = self.rows[-1]["end"] if self.rows else 0.0
        self.songs = [(r["title"] or "?", r["artist"] or "") for r in self.rows]
        self.name = main._mix_name()
        saved = st.session.extra.get("disc") or {}
        self.s = author.DiscSettings.from_dict({**saved, "kind": kind})
        if not saved:
            self.s.tv = author.usual_tv()
        if saved.get("kind") != kind or saved.get("size") not in author.SIZES[kind]:
            self.s.size = author.usual_size(kind, self.seconds, len(self.rows))
        self.c = self.s.menu
        self.out: Path | None = None
        self._covers: list[str] | None = None
        self.pages = QStackedWidget()
        self.pages.addWidget(self._menu_page())
        self.pages.addWidget(scrollable(self._disc_page()))
        lay = QVBoxLayout(self)
        lay.addWidget(self.pages, 1)
        row = QHBoxLayout()
        self.b_back = QPushButton("‹ Back")
        self.b_cancel = QPushButton("Cancel")
        self.b_next = QPushButton()
        self.b_next.setDefault(True)
        self.b_back.clicked.connect(lambda: self._show(0))
        self.b_cancel.clicked.connect(self.reject)
        self.b_next.clicked.connect(self._next)
        self.where = QLabel()
        self.where.setStyleSheet(NOTE)
        row.addWidget(self.b_back); row.addWidget(self.where); row.addStretch(1); row.addWidget(self.b_cancel); row.addWidget(self.b_next)
        lay.addLayout(row)
        room = (self.screen() or main.screen()).availableGeometry()
        self.resize(min(1240, room.width() - 40), min(800, room.height() - 60))
        self._sync()
        self._show(0)

    # ------------------------------------------------------------ the menu
    def _menu_page(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        head = QHBoxLayout()
        self.l_styles = QLabel("<b>Choose a menu style</b>")
        head.addWidget(self.l_styles)
        head.addStretch(1)
        self.jump = QComboBox()                             # (a short way to a group)
        self.jump.setToolTip("Go to a group of styles")
        for g, keys in menus.GROUPS.items():
            self.jump.addItem(g, keys[0])
        self.jump.activated.connect(self._jump)
        head.addWidget(self.jump)
        left.addLayout(head)
        self.styles = StyleList()
        for g, keys in menus.GROUPS.items():
            self.styles.add_heading(g)
            for key in keys:
                self.styles.add_style(menus.STYLES[key])
        self.styles.select(self.c.style)
        self.styles.currentItemChanged.connect(self._style_picked)
        self.styles.verticalScrollBar().valueChanged.connect(self._scrolled)
        left.addWidget(self.styles, 1)
        lay.addLayout(left)
        right = QVBoxLayout()
        self.preview = MenuPreview(self.songs, self.name, self._visual_for, self._cover_files, self.state.plan.master_bpm)
        right.addWidget(self.preview, 1)
        self.about = QLabel()
        self.about.setStyleSheet(NOTE)
        self.about.setWordWrap(True)
        right.addWidget(self.about)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.title = QLineEdit(self.c.title)
        self.title.setPlaceholderText(self.name)
        self.title.setToolTip("The title at the top of the menu (the project's name unless you write something else)")
        self.title.textChanged.connect(lambda t: self._set(title=t.strip()))
        self.artists = QCheckBox("Show the artists' names")
        self.artists.setChecked(self.c.artists)
        self.artists.toggled.connect(lambda on: self._set(artists=on))
        t = QHBoxLayout()
        t.addWidget(self.title, 1); t.addWidget(self.artists)
        form.addRow("Title", t)
        self.music = QComboBox()
        for k, v in (("song", "A part of the mix"), ("file", "A music file…"), ("none", "No music")):
            self.music.addItem(v, k)
        self.music.setCurrentIndex(max(0, self.music.findData(self.c.music)))
        self.music.activated.connect(self._music_picked)
        self.song = QComboBox()
        self.song.addItem("The app picks the best part", 0)
        for k, (title, artist) in enumerate(self.songs):
            self.song.addItem(f"{k + 1}. {title}" + (f" - {artist}" if artist else ""), k + 1)
        self.song.setCurrentIndex(max(0, self.song.findData(self.c.music_song)))
        self.song.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.song.setMinimumContentsLength(18)
        self.song.currentIndexChanged.connect(lambda _i: self._set(music_song=int(self.song.currentData() or 0)))
        self.file = QPushButton()
        self.file.clicked.connect(self._pick_music)
        m = QHBoxLayout()
        m.addWidget(self.music); m.addWidget(self.song, 1); m.addWidget(self.file, 1)
        form.addRow("Menu music", m)
        # only for styles where they can be chosen
        self.b_picture = QPushButton("Choose a picture or video…")
        self.b_picture.clicked.connect(self._pick_picture)
        self.visual = QComboBox()
        self.visual.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.visual.setMinimumContentsLength(18)
        self.visual.addItem("The visual of the song that's playing", "")
        for sh in self.state.shaders.all():
            self.visual.addItem(visual_label(sh), sh.id)
        self.visual.setCurrentIndex(max(0, self.visual.findData(self.c.visual)))
        self.visual.currentIndexChanged.connect(lambda _i: self._set(visual=self.visual.currentData() or ""))
        self.dim = QSlider(Qt.Orientation.Horizontal)
        self.dim.setRange(0, 85)
        self.dim.setValue(self.c.dim)
        self.dim.setToolTip("Makes the background darker, so the words stand out")
        self.dim.setFixedWidth(120)
        self.dim.valueChanged.connect(lambda v: self._set(dim=v))
        self.l_dim = QLabel("Darken")
        b = QHBoxLayout()
        b.addWidget(self.b_picture, 1); b.addWidget(self.visual, 1); b.addWidget(self.l_dim); b.addWidget(self.dim)
        self.r_back = QWidget(); self.r_back.setLayout(b); b.setContentsMargins(0, 0, 0, 0)
        form.addRow("Background", self.r_back)
        self.letters = QComboBox()
        for k, v in menus.LETTERING.items():
            self.letters.addItem(v[0], k)
        self.letters.setCurrentIndex(max(0, self.letters.findData(self.c.letters)))
        self.letters.currentIndexChanged.connect(lambda _i: self._set(letters=self.letters.currentData()))
        self.b_colour = QPushButton("Colour…")
        self.b_colour.setToolTip("The colour of the chosen song")
        self.b_colour.clicked.connect(self._pick_colour)
        x = QHBoxLayout()
        x.addWidget(self.letters, 1); x.addWidget(self.b_colour)
        self.r_letters = QWidget(); self.r_letters.setLayout(x); x.setContentsMargins(0, 0, 0, 0)
        form.addRow("Lettering", self.r_letters)
        self.form = form
        right.addLayout(form)
        lay.addLayout(right, 1)
        return w

    def resizeEvent(self, e):                               # noqa: N802
        """Two columns of styles when there's room for them, else one."""
        n = 2 if self.width() >= 1080 else 1
        self.styles.set_columns(n)
        self.l_styles.setVisible(n == 2)
        self.jump.setMaximumWidth(self.styles.width() if n == 1 else 16777215)
        super().resizeEvent(e)

    def _jump(self, _i: int) -> None:
        self.styles.show_group(self.jump.currentText())

    def _scrolled(self, _v: int) -> None:
        g = self.styles.group_at_top()
        if g and g != self.jump.currentText():
            self.jump.setCurrentIndex(self.jump.findText(g))

    def _set(self, **k) -> None:
        for name, v in k.items():
            setattr(self.c, name, v)
        self._sync()

    def _sync(self) -> None:
        """Show what goes with the choices."""
        st = menus.STYLES[self.c.style]
        self.about.setText(f"<b>{st.name}</b> - {st.about}. Try it: point and click, or use the arrow keys and Enter.")
        self.form.setRowVisible(self.r_back, st.backdrop in ("own", "visual"))
        self.form.setRowVisible(self.r_letters, st.key in menus.FREE)
        self.b_picture.setVisible(st.backdrop == "own")
        self.visual.setVisible(st.backdrop == "visual")
        name = Path(self.c.picture).name if self.c.picture else ""
        gone = bool(name) and not Path(self.c.picture).is_file()
        self.b_picture.setText(f"{name} (not found)…" if gone else name or "Choose a picture or video…")
        self.song.setVisible(self.c.music == "song")
        self.file.setVisible(self.c.music == "file")
        self.file.setText(Path(self.c.music_file).name if self.c.music_file else "Choose a music file…")
        c = QColor(self.c.accent)
        pm = QPixmap(18, 18)
        pm.fill(c)
        self.b_colour.setIcon(QIcon(pm))
        self.preview.show_choice(self.c)

    def _style_picked(self, it, _old=None):
        key = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if not key:
            return
        self._set(style=key)
        if self.c.style == "own" and not self.c.picture:
            QTimer.singleShot(0, self._pick_picture)

    def _pick_picture(self):
        d = str(Path(self.c.picture).parent) if self.c.picture else str(self.main.settings.value("last_dir", ""))
        f, _ = QFileDialog.getOpenFileName(self, "Your own menu background", d, PICTURES)
        if f:
            self._set(picture=f)

    def _pick_music(self):
        d = str(Path(self.c.music_file).parent) if self.c.music_file else str(self.main.settings.value("last_dir", ""))
        f, _ = QFileDialog.getOpenFileName(self, "Music for the menu", d, SOUNDS)
        if f:
            self._set(music_file=f)
        return bool(f)

    def _music_picked(self, _i):
        kind = self.music.currentData()
        if kind == "file" and not self.c.music_file and not self._pick_music():
            self.music.setCurrentIndex(self.music.findData(self.c.music))
            return
        self._set(music=kind)

    def _pick_colour(self):
        c = QColorDialog.getColor(QColor(self.c.accent), self, "Colour of the chosen song")
        if c.isValid():
            self._set(accent=c.name())

    def _visual_for(self, c: menus.Choice):
        """The visual behind the menu (as author.make_disc picks it)."""
        from ..video import resolve_assignments
        st = self.state
        sh = st.shaders.get(c.visual) if c.visual else None
        if sh is None:
            k = author.song_for_menu(st.plan, st.lib, c.music_song)
            sid = str(resolve_assignments(st.plan, st.lib, st.video, st.shaders)[k])
            sh = None if sid.startswith("@clip:") else st.shaders.get(sid)
        return sh or BUILTIN["builtin:plasma"]

    def _cover_files(self) -> list[str]:
        """The covers of the first songs (on the drawing thread, once)."""
        if self._covers is None:
            from .. import songinfo
            st, got = self.state, []
            for t in st.plan.tracks[:60]:
                try:
                    f = songinfo.current_cover(st.session.extra, t.song_id, st.paths.get(t.song_id), self.main.tmp)
                except Exception:  # noqa: BLE001 - (a song without one, or that can't be read)
                    f = None
                if f and f not in got:
                    got.append(f)
                if len(got) >= 40:
                    break
            self._covers = got
        return self._covers

    # ------------------------------------------------------------ the disc image
    def _disc_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<h3>{author.KINDS[self.kind]} image</h3>"))
        about = QLabel(f"The app makes one <b>.iso</b> file with the whole {author.KINDS[self.kind]} in it. Burn it with any program that burns disc images, "
                       "or open it in a player such as VLC to try it first.")
        about.setWordWrap(True)
        lay.addWidget(about)
        lay.addSpacing(8)
        g = QGridLayout()
        g.setColumnStretch(1, 1)
        g.setVerticalSpacing(10)
        here = project.default_dir(project.EXPORTS)
        self._kept_dir = here is None                       # (no project folder: remember the last one used)
        d = str(here) if here else str(self.main.settings.value("last_export_dir", "") or Path.home())
        self.folder = QLineEdit(d)
        self.folder.textChanged.connect(self._weigh)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._pick_folder)
        self.iso = QLineEdit(self.name)
        self.iso.textChanged.connect(self._weigh)
        self.size_ = QComboBox()
        for k, (label, _n) in author.SIZES[self.kind].items():
            self.size_.addItem(label, k)
        self.size_.setCurrentIndex(max(0, self.size_.findData(self.s.size)))
        self.size_.currentIndexChanged.connect(self._weigh)
        self.tv = QComboBox()
        if self.kind == "dvd":
            for k, v in author.TVS.items():
                self.tv.addItem(v, k)
            self.tv.setCurrentIndex(max(0, self.tv.findData(self.s.tv)))
            self.tv.setToolTip("Which TVs it's for. Players in the Americas and Japan usually only play NTSC; most others play both.")
        else:
            for k, v in author.PICTURES.items():
                self.tv.addItem(v, k)
            self.tv.setCurrentIndex(max(0, self.tv.findData(self.s.picture)))
        self.tv.currentIndexChanged.connect(self._weigh)
        for r, (label, x, more) in enumerate((("Save it in", self.folder, browse), ("Name of the disc image", self.iso, QLabel(".iso")), ("Size of the disc", self.size_, None),
                                              ("TV system" if self.kind == "dvd" else "Picture", self.tv, None))):
            g.addWidget(QLabel(label), r, 0)
            g.addWidget(x, r, 1)
            if more is not None:
                g.addWidget(more, r, 2)
        lay.addLayout(g)
        lay.addSpacing(10)
        box = QFrame()
        box.setFrameShape(QFrame.Shape.StyledPanel)
        box.setStyleSheet("QFrame { background: #1b1d23; border: 1px solid #3a3f4b; border-radius: 8px } QLabel { border: 0; background: transparent }")
        v = QVBoxLayout(box)
        self.facts = QLabel()
        self.facts.setWordWrap(True)
        self.fill = QProgressBar()
        self.fill.setTextVisible(False)
        self.fill.setFixedHeight(12)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        v.addWidget(self.facts); v.addWidget(self.fill); v.addWidget(self.warn)
        lay.addWidget(box)
        lay.addSpacing(10)
        self.shot = QLabel()                                # the menu that was chosen
        self.shot_name = QLabel()
        self.shot_name.setStyleSheet(NOTE)
        lay.addWidget(self.shot)
        lay.addWidget(self.shot_name)
        lay.addItem(QSpacerItem(1, 1, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding))
        self._ready = True
        return w

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Where to save the disc image", self.folder.text())
        if d:
            self.folder.setText(d)

    def _path(self) -> Path | None:
        name = self.iso.text().strip()
        if name.lower().endswith(".iso"):
            name = name[:-4].strip()
        name = "".join("-" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name).strip(" .")
        d = self.folder.text().strip()
        return Path(d) / f"{name}.iso" if name and d else None

    def _weigh(self, *_):
        """What fits, and how it'll look."""
        if not getattr(self, "_ready", False):
            return
        self.s.size = self.size_.currentData()
        if self.kind == "dvd":
            self.s.tv = self.tv.currentData()
        else:
            self.s.picture = self.tv.currentData()
        p = author.plan_disc(self.s, self.seconds, len(self.rows), len(self.preview.menu.pages) if self.preview.menu else 0)
        cap = self.s.capacity
        sound = "uncompressed" if p.sound == "pcm" else f"Dolby Digital, {p.sound_rate // 1000} kbit/s"
        self.facts.setText(f"<b>{len(self.rows)} song{'s' if len(self.rows) != 1 else ''}, {fmt_length(self.seconds)}</b>, with a chapter for every song where the cue sheet marks it."
                           f"<br>Picture quality: <b>{author.QUALITY[p.quality]}</b>. Sound: {sound}."
                           + (f"<br>The image will be about <b>{p.bytes / author.GB:.1f} GB</b>." if p.fits else ""))
        self.fill.setRange(0, 1000)
        self.fill.setValue(min(1000, int(1000 * p.bytes / cap)))
        note, bad = author.advice(p), not p.fits
        path = self._path()
        if path is None:
            note, bad = "Give the disc image a name and a folder.", True
        elif not path.parent.is_dir():
            note, bad = "That folder doesn't exist.", True
        elif p.fits and p.bytes >= 2 ** 32 and author.fat32(path.parent):
            note, bad = "That drive is formatted as FAT32, which can't hold files of 4 GB or more. Choose a folder on another drive.", True
        elif p.fits:
            need = p.bytes + self.seconds * audio_io.SR * 6 + 5e8
            try:
                free = shutil.disk_usage(path.parent).free
            except OSError:
                free = need
            if free < need:
                note, bad = f"There isn't enough room on that drive: about {need / author.GB:.1f} GB is needed while it's being made, and {free / author.GB:.1f} GB is free.", True
        self.warn.setText(note)
        self.warn.setStyleSheet("color:#ff7a85" if bad else "color:#e0a030")
        self.warn.setVisible(bool(note))
        self.problem = note if bad else ""
        if self.pages.currentIndex() == 1:
            self.b_next.setEnabled(not bad)

    # ------------------------------------------------------------ going on
    def _show(self, k: int):
        self.pages.setCurrentIndex(k)
        self.b_back.setVisible(k == 1)
        self.b_next.setText("Next: the disc image ›" if k == 0 else "Create Disc")
        self.b_next.setEnabled(True)
        self.where.setText("Step 1 of 2: the menu" if k == 0 else "Step 2 of 2: the disc image")
        if k == 1:
            a = self.preview._area().toRect()
            pm = self.preview.grab(a)
            self.shot.setPixmap(pm.scaled(QSize(400, 225) * pm.devicePixelRatio(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.shot_name.setText(f"The menu: {menus.STYLES[self.c.style].name}")
            self._weigh()
            self.iso.setFocus()
        else:
            self.preview.setFocus()

    def _next(self):
        if self.pages.currentIndex() == 0:
            if self.c.style == "own" and not (self.c.picture and Path(self.c.picture).is_file()):
                if QMessageBox.question(self, APP, "No picture or video is chosen for the background, so it would be a plain dark one.\n\nCarry on like that?") != QMessageBox.StandardButton.Yes:
                    return
            self._show(1)
            return
        self._weigh()
        path = self._path()
        if self.problem or path is None:
            return
        if path.exists() and QMessageBox.question(self, APP, f"{path.name} is already there. Replace it?") != QMessageBox.StandardButton.Yes:
            return
        self.out = path
        self.accept()

    def keep(self) -> None:
        """Remember the choices: the disc's with the project, the folder for next time."""
        ex, new = self.state.session.extra, self.s.to_dict()
        if ex.get("disc") != new:
            ex["disc"] = new
            self.state.dirty = True
            self.state.title_changed.emit()
        if self._kept_dir and self.out is not None:
            self.main.settings.setValue("last_export_dir", str(self.out.parent))

    def done(self, r):
        self.preview.stop()
        super().done(r)
