"""Find a music video on YouTube and download it into the project's clips folder ("Find a video on YouTube…")."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QProgressBar, QPushButton,
                               QVBoxLayout)

from .. import youtube


def length(s: int) -> str:
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def views(n: int) -> str:
    for size, letter in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= size:
            return f"{n / size:.1f}".rstrip("0").rstrip(".") + f"{letter} views"
    return f"{n} view{'' if n == 1 else 's'}" if n else ""


class YouTubeDialog(QDialog):
    """title / artist: the song. seconds: how long it is. folder(): where a video goes (asked when it's downloaded).
    After it's accepted, `file` is the downloaded video."""
    _answer = Signal(int, str, object, object)        # (which job, what, for which video, result), from other threads
    _progress = Signal(int, str, float)

    def __init__(self, title: str, artist: str, seconds: float, folder, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Find a video on YouTube")
        self.setMinimumSize(620, 480)
        self.seconds, self.folder, self.file = float(seconds or 0), folder, None
        self._job, self._busy, self._stop = 0, "", threading.Event()
        lay = QVBoxLayout(self)
        head = QLabel()
        head.setTextFormat(Qt.TextFormat.PlainText)
        head.setText("A video for: " + (f"{artist} – " if artist else "") + title + (f"  ({length(int(seconds))})" if seconds else ""))
        head.setWordWrap(True)
        lay.addWidget(head)
        row = QHBoxLayout()
        self.words = QLineEdit(youtube.words(title, artist))
        self.words.setPlaceholderText("What to look for, or a YouTube link")
        self.words.setToolTip("Change the words and search again, or paste the link of a video")
        self.b_find = QPushButton("Search")
        self.b_find.setAutoDefault(False)
        row.addWidget(self.words, 1); row.addWidget(self.b_find)
        lay.addLayout(row)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True); self.note.setStyleSheet("color:#8b93a1")
        lay.addWidget(self.note)
        self.list = QListWidget()
        self.list.setIconSize(QSize(128, 72))
        self.list.setSpacing(2)
        self.list.setWordWrap(True)
        lay.addWidget(self.list, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        self.b_watch = QPushButton("Watch on YouTube")
        self.b_watch.setToolTip("Open the video in your web browser, to see if it's the right one")
        self.b_get = QPushButton("Get the tools")
        self.b_use = QPushButton("Use this video")
        self.b_use.setToolTip("Download it into the project's clips folder and show it while this song plays (or double-click it)")
        self.b_cancel = QPushButton("Cancel")
        for b in (self.b_watch, self.b_get, self.b_use, self.b_cancel):
            b.setAutoDefault(False)
        row.addWidget(self.b_watch); row.addStretch(1)
        row.addWidget(self.b_get); row.addWidget(self.b_use); row.addWidget(self.b_cancel)
        lay.addLayout(row)
        self._answer.connect(self._answered)
        self._progress.connect(self._show_progress)
        self.b_find.clicked.connect(self.search)
        self.words.returnPressed.connect(self.search)
        self.b_get.clicked.connect(self._get_tools)
        self.b_use.clicked.connect(self._use)
        self.b_cancel.clicked.connect(self._cancel)
        self.b_watch.clicked.connect(self._watch)
        self.list.itemDoubleClicked.connect(lambda _: self._use())
        self.list.currentRowChanged.connect(lambda _: self._buttons())
        if youtube.ready():
            self.search()
        else:
            self.note.setText("Searching YouTube needs two free programs, yt-dlp and Deno. They're about 65 MB to download, come from "
                              "their own GitHub pages, and are kept with the app's data. This is only needed once.")
        self._buttons()

    # ------------------------------------------------------------------ jobs
    def _start(self, what: str, fn, who=None):
        """Run fn(cancel) on a thread of its own; what it returns (or its error) comes back to _answered."""
        self._stop.set()                               # (whatever was still going is not wanted any more)
        self._stop = stop = threading.Event()
        self._job += 1
        n, self._busy = self._job, what
        self._thread(n, what, who, lambda: fn(stop.is_set))
        self._buttons()

    def _thread(self, n, what, who, fn):
        def run():
            try:
                got = fn()
            except Exception as e:  # noqa: BLE001 - shown to you
                got = e
            try:
                self._answer.emit(n, what, who, got)
            except RuntimeError:                       # (the window was closed meanwhile)
                pass
        threading.Thread(target=run, name="youtube " + what, daemon=True).start()

    def _say_from(self, n):
        def say(text, f):
            try:
                self._progress.emit(n, text, f)
            except RuntimeError:
                pass
        return say

    def _buttons(self):
        v, tools = self.current(), youtube.ready()
        self.b_get.setVisible(not tools)
        self.b_use.setVisible(tools)
        self.b_get.setEnabled(not self._busy)
        self.b_find.setEnabled(tools and self._busy != "download")
        self.words.setEnabled(self._busy != "download")
        self.list.setEnabled(self._busy != "download")
        self.b_use.setEnabled(v is not None and not self._busy)
        self.b_watch.setEnabled(v is not None)
        self.b_cancel.setText("Stop" if self._busy in ("download", "tools") else "Cancel")
        self.bar.setVisible(self._busy in ("download", "tools"))

    def _show_progress(self, n, text, f):
        if n == self._job and self._busy:
            self.note.setText(text)
            self.bar.setValue(int(f * 1000))

    def _get_tools(self):
        self.bar.setValue(0)
        say = self._say_from(self._job + 1)
        self._start("tools", lambda cancel: youtube.get_tools(say, cancel))

    def search(self):
        if not youtube.ready() or self._busy == "download":
            return
        text = self.words.text()
        if not text.strip():
            return
        self.list.clear()
        self.note.setText("Searching YouTube…")
        self._start("search", lambda cancel: youtube.search(text, cancel=cancel))

    def current(self):
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def _use(self):
        v = self.current()
        if v is None or self._busy:
            return
        folder = self.folder()
        self.bar.setValue(0)
        self.note.setText("Starting the download…")
        say = self._say_from(self._job + 1)
        self._start("download", lambda cancel: youtube.download(v, folder, say, cancel))

    def _watch(self):
        v = self.current()
        if v is not None:
            QDesktopServices.openUrl(QUrl(v.url))

    def _cancel(self):
        if self._busy in ("download", "tools"):
            self._stop.set()
            self.note.setText("Stopping…")
        else:
            self.reject()

    def done(self, r):
        self._stop.set()
        super().done(r)

    # ------------------------------------------------------------------ answers
    def _answered(self, n: int, what: str, v, got):
        if what == "thumb":
            if n == self._job or self._busy == "download":
                pm = QPixmap.fromImage(QImage.fromData(got)) if isinstance(got, bytes) else QPixmap()
                for r in range(self.list.count()):
                    it = self.list.item(r)
                    if not pm.isNull() and it.data(Qt.ItemDataRole.UserRole) is v:
                        it.setIcon(QIcon(pm.scaled(128, 72, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                   Qt.TransformationMode.SmoothTransformation).copy(0, 0, 128, 72)))
            return
        if n != self._job:
            return
        self._busy = ""
        if isinstance(got, youtube.Cancelled):
            self.note.setText("Stopped.")
        elif isinstance(got, Exception):
            self.note.setText({"search": "The search didn't work. ", "download": "That video couldn't be downloaded. ",
                               "tools": ""}[what] + str(got))
        elif what == "tools":
            self.search()
            return
        elif what == "download":
            self.file = Path(got)
            self.accept()
            return
        else:
            self._found(got)
        self._buttons()

    def _found(self, vids):
        if not vids:
            self.note.setText("Nothing found. Try fewer words, or paste a link.")
            return
        self.note.setText("Pick the right one and press “Use this video”. It's lined up with the song by its sound afterwards.")
        blank = QPixmap(128, 72)
        blank.fill(Qt.GlobalColor.black)
        for v in vids:
            about = [v.channel, length(v.duration) if v.duration else "", views(v.views),
                     "same length as the song" if v.duration and self.seconds and abs(v.duration - self.seconds) <= 3 else ""]
            it = QListWidgetItem(QIcon(blank), v.title + "\n" + "  ·  ".join(x for x in about if x))
            it.setData(Qt.ItemDataRole.UserRole, v)
            self.list.addItem(it)
            if v.thumb:
                self._thread(self._job, "thumb", v, lambda u=v.thumb: youtube.get_thumb(u))
        self.list.setCurrentRow(0)
