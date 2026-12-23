"""One dialog for a song's information (cover art, artist, title), used by the mix window and the studio.
It starts with what is in the song now; "Reset" goes back to what the audio file itself says."""
from __future__ import annotations

import tempfile
import threading

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)

from .. import songlookup

IMAGES = "Images (*.png *.jpg *.jpeg *.webp *.bmp)"


class SongInfoDialog(QDialog):
    """artist/title: what is used now. cover: a picture file in use now (or None). file_*: what the audio file says
    (used by Reset); file_cover is a picture taken from the file (or None). duration: the song's seconds (tells versions
    apart when it's looked up online); tmp: a folder for covers from there."""
    _answer = Signal(int, str, object, object)        # (which search, what, for which match, result), from other threads

    def __init__(self, artist: str, title: str, cover: str | None, file_artist: str, file_title: str,
                 file_cover: str | None, parent=None, heading: str = "", start_dir: str = "", duration: float = 0.0, tmp=None):
        super().__init__(parent)
        self.setWindowTitle("Song information")
        self.file_artist, self.file_title, self.file_cover = file_artist, file_title, file_cover
        self.start_dir = start_dir
        self.duration, self.tmp = float(duration or 0.0), tmp or tempfile.gettempdir()
        self._asked = 0                        # (answers to an earlier search are ignored)
        self.action: object = "keep"           # "keep" | "file" | "none" | picture path
        self._shown = cover
        lay = QVBoxLayout(self)
        if heading:
            h = QLabel(heading)
            h.setStyleSheet("color:#8b93a1")
            h.setWordWrap(True)
            lay.addWidget(h)
        top = QHBoxLayout()
        self.pic = QLabel()
        self.pic.setFixedSize(150, 150)
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pic.setStyleSheet("background:#111;border:1px solid #3a3f4b;border-radius:6px;color:#8b93a1")
        top.addWidget(self.pic)
        col = QVBoxLayout()
        self.b_choose = QPushButton("Choose picture…")
        self.b_none = QPushButton("No cover")
        self.b_file = QPushButton("Use the file's cover")
        for b in (self.b_choose, self.b_none, self.b_file):
            col.addWidget(b)
        col.addStretch(1)
        top.addLayout(col)
        lay.addLayout(top)
        form = QFormLayout()
        self.artist = QLineEdit(artist)
        self.title = QLineEdit(title)
        form.addRow("Artist", self.artist)
        form.addRow("Title", self.title)
        lay.addLayout(form)
        self.b_find = QPushButton("Find info online")
        self.b_find.setToolTip("Look the song up in Apple Music's and Deezer's catalogues (only the artist and title typed "
                               "above are sent). Nothing changes until you pick a match.")
        self.b_find.setAutoDefault(False)
        lay.addWidget(self.b_find)
        self.found_note = QLabel()
        self.found_note.setWordWrap(True)
        self.found_note.setStyleSheet("color:#8b93a1")
        self.found_note.hide()
        lay.addWidget(self.found_note)
        self.found = QListWidget()
        self.found.setIconSize(QSize(48, 48))
        self.found.setMinimumSize(430, 190)
        self.found.hide()
        lay.addWidget(self.found, 1)
        self.b_use = QPushButton("Use this")
        self.b_use.setToolTip("Put this artist, title and cover in the boxes above (or double-click the match)")
        self.b_use.setAutoDefault(False)
        self.b_use.hide()
        lay.addWidget(self.b_use)
        self.b_find.clicked.connect(self._find)
        self.b_use.clicked.connect(self._use)
        self.found.itemDoubleClicked.connect(lambda _: self._use())
        self.found.currentRowChanged.connect(lambda r: self.b_use.setEnabled(r >= 0))
        self._answer.connect(self._answered)
        self.b_reset = QPushButton("Reset everything to the file's own information")
        lay.addWidget(self.b_reset)
        bb = self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.b_choose.clicked.connect(self._choose)
        self.b_none.clicked.connect(lambda: self._set("none", None))
        self.b_file.clicked.connect(lambda: self._set("file", self.file_cover))
        self.b_reset.clicked.connect(self._reset)
        self.b_file.setEnabled(True)
        self._show()

    def _show(self):
        pm = QPixmap(self._shown) if self._shown else QPixmap()
        if pm.isNull():
            self.pic.setPixmap(QPixmap())
            self.pic.setText("no cover")
        else:
            self.pic.setPixmap(pm.scaled(146, 146, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _set(self, action, shown):
        self.action, self._shown = action, shown
        self._show()

    def _choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Cover art", self.start_dir, IMAGES)
        if p:
            self._set(p, p)

    # -- looked up online
    def _off(self, what: str, who, fn):
        """Run fn on a thread of its own; its result (or the error) comes back to _answered."""
        n = self._asked

        def run():
            try:
                got = fn()
            except Exception as e:  # noqa: BLE001 - shown to you
                got = e
            try:
                self._answer.emit(n, what, who, got)
            except RuntimeError:                       # (the window was closed meanwhile)
                pass
        threading.Thread(target=run, name="song lookup", daemon=True).start()

    def _find(self):
        self._asked += 1
        self.found.clear()
        self._say("Looking it up…")
        self.b_find.setEnabled(False)
        self.b_use.setEnabled(False)
        artist, title, seconds = self.artist.text(), self.title.text(), self.duration
        self._off("found", None, lambda: songlookup.search(title, artist, seconds))

    def _say(self, text: str):
        self.found_note.setText(text)
        self.found_note.setVisible(bool(text))

    def _use(self):
        it = self.found.currentItem()
        if it is None:
            return
        m = it.data(Qt.ItemDataRole.UserRole)
        self.artist.setText(m.artist or self.artist.text())
        self.title.setText(m.title)
        self._asked += 1                               # (a cover still on its way for another match is not wanted now)
        if m.cover:
            self._say("Getting the cover…")
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            tmp = self.tmp
            self._off("cover", m, lambda: songlookup.save_cover(m, tmp))
        else:
            self._say("Artist and title filled in. That match has no cover, so the cover stays as it was.")

    def _answered(self, n: int, what: str, m, got):
        if what == "thumb":
            if not isinstance(got, Exception):
                pm = QPixmap.fromImage(QImage.fromData(got))
                for r in range(self.found.count()):
                    if self.found.item(r).data(Qt.ItemDataRole.UserRole) is m and not pm.isNull():
                        self.found.item(r).setIcon(QIcon(pm))
            return
        if n != self._asked:
            return
        self.b_find.setEnabled(True)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
        if what == "cover":
            if isinstance(got, Exception) or QPixmap(got).isNull():
                self._say("Artist and title filled in, but the cover couldn't be downloaded, so it stays as it was.")
            else:
                self._set(got, got)
                self._say("Filled in. Check it, then press OK to keep it.")
        elif isinstance(got, Exception):
            self._say(str(got) if isinstance(got, songlookup.LookupFailed) else f"That didn't work: {got}")
        elif not got:
            self._say("No matches. Try a shorter title, or fix the artist, and look again.")
        else:
            self._say("Pick the right one and press Use this. Nothing is kept until you press OK.")
            blank = QPixmap(48, 48)
            blank.fill(Qt.GlobalColor.black)
            for m in got:
                about = [m.album + (f" ({m.year})" if m.year else ""),
                         f"{m.duration // 60}:{m.duration % 60:02d}" if m.duration else "", m.source]
                it = QListWidgetItem(QIcon(blank), f"{m.title} - {m.artist}\n" + "  ·  ".join(x for x in about if x))
                it.setData(Qt.ItemDataRole.UserRole, m)
                self.found.addItem(it)
                if m.thumb:
                    self._off("thumb", m, lambda u=m.thumb: songlookup.get_image(u))
            self.found.show()
            self.b_use.show()
            self.found.setCurrentRow(0)

    def _reset(self):
        self.artist.setText(self.file_artist)
        self.title.setText(self.file_title)
        self._set("file", self.file_cover)

    def values(self) -> dict:
        return {"artist": self.artist.text().strip(), "title": self.title.text().strip(), "cover": self.action}
