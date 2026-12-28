""""Export audio": which format, how good, and then where to."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QRadioButton, QVBoxLayout)

from .. import formats, prefs

KEEP = "export_format"               # {"last": "mp3", "mp3": "320", "wav": "16", …}


RADIO = """QRadioButton { font-size: 15px; font-weight: 600; margin-top: 7px; spacing: 8px }
QRadioButton::indicator { width: 12px; height: 12px; border-radius: 8px; border: 2px solid #8b93a5; background: #23262f }
QRadioButton::indicator:hover { border-color: #e6e9ef }
QRadioButton::indicator:checked { border-color: #ff5c7a; background: qradialgradient(cx:.5, cy:.5, radius:.5, fx:.5, fy:.5, stop:0 #ff5c7a, stop:.55 #ff5c7a, stop:.7 #23262f, stop:1 #23262f) }"""


def size_text(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= .95e9 else f"{max(1, round(n / 1e6))} MB"


class FormatDialog(QDialog):
    """seconds: how long the sound is (0: not known). only: the keys of the formats to choose from (None: all of them)."""

    def __init__(self, title: str, seconds: float = 0.0, only=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.seconds = seconds
        kept = prefs.get(KEEP)
        self.kept = dict(kept) if isinstance(kept, dict) else {}
        self.formats = [f for f in formats.available() if only is None or f.key in only]
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.addWidget(QLabel("<h3 style='margin:0'>Which format would you like?</h3>"))
        self.group = QButtonGroup(self)
        self.radio: dict[str, QRadioButton] = {}
        cols = QHBoxLayout()
        cols.setSpacing(28)
        for heading, lossless in (("Smaller files", False), ("Full quality", True)):
            grid = QGridLayout()
            grid.setVerticalSpacing(1)
            h = QLabel(heading)
            h.setStyleSheet("font-weight: 700; color: #b9c0cd")
            grid.addWidget(h, 0, 0)
            row = 1
            for f in (f for f in self.formats if f.lossless is lossless):
                b = QRadioButton(f.name)
                b.setStyleSheet(RADIO)
                b.setAccessibleDescription(f.about)
                about = QLabel(f.about)
                about.setStyleSheet("color: #b9c0cd; margin-left: 24px")
                about.setWordWrap(True)
                about.setMinimumWidth(330)
                about.mousePressEvent = lambda _e, b=b: b.setChecked(True)
                grid.addWidget(b, row, 0); grid.addWidget(about, row + 1, 0)
                self.group.addButton(b)
                self.radio[f.key] = b
                b.toggled.connect(lambda on, f=f: on and self._show(f))
                row += 2
            grid.setRowStretch(row, 1)
            cols.addLayout(grid, 1)
        lay.addLayout(cols)
        line = QHBoxLayout()
        lb = QLabel("&Quality")
        self.combo = QComboBox()
        self.combo.setMinimumWidth(240)
        lb.setBuddy(self.combo)
        self.size = QLabel()
        self.size.setStyleSheet("color: #b9c0cd")
        self.combo.currentIndexChanged.connect(self._sum)
        line.addWidget(lb); line.addWidget(self.combo); line.addSpacing(10); line.addWidget(self.size, 1)
        lay.addLayout(line)
        end = QHBoxLayout()
        end.addStretch(1)
        c = QPushButton("Cancel")
        c.setAutoDefault(False)
        c.clicked.connect(self.reject)
        self.go = QPushButton("Choose where to save it…")
        self.go.setDefault(True)
        self.go.clicked.connect(self.accept)
        end.addWidget(c); end.addWidget(self.go)
        lay.addLayout(end)
        self.format = self.formats[0]
        self.radio.get(self.kept.get("last"), self.radio["wav"]).setChecked(True)

    def _show(self, f):
        self.format = f
        self.combo.blockSignals(True)
        self.combo.clear()
        for q in f.qualities:
            self.combo.addItem(q.label, q.id)
        self.combo.setCurrentIndex(max(0, self.combo.findData(self.kept.get(f.key))))
        self.combo.blockSignals(False)
        self._sum()

    def quality(self) -> formats.Quality:
        return self.format.quality(self.combo.currentData())

    def _sum(self, *_):
        self.kept[self.format.key] = self.quality().id
        self.size.setText(f"About {size_text(self.quality().bytes_a_second * self.seconds)}" if self.seconds > 0 else "")

    def accept(self):
        self.kept["last"] = self.format.key
        prefs.set(KEEP, self.kept)
        super().accept()


def ask_audio_file(parent, title: str, folder, name: str, seconds: float = 0.0, only=None):
    """Ask for the format, then for the file. -> (the file, its quality for audio_io.Writer), or None."""
    d = FormatDialog(title, seconds, only, parent)
    d.setWindowModality(Qt.WindowModality.WindowModal)
    if not d.exec():
        return None
    f, q = d.format, d.quality()
    typed, _ = QFileDialog.getSaveFileName(parent, title, str(Path(folder) / (name + f.ext)), f"{f.name} (*{f.ext})")
    if not typed:
        return None
    path = formats.named(typed, f)
    if path != Path(typed) and path.exists() and QMessageBox.question(
            parent, title, f"“{path.name}” is there already. Replace it?") != QMessageBox.StandardButton.Yes:
        return None                                          # (the file window only asked about the name as it was typed)
    return path, f"{f.key}:{q.id}"
