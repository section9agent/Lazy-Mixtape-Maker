"""Make a real mixtape: how long the tape is, what goes on which side, and a look at the card and the labels."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .. import prefs, tape
from .fit import FitImage
from .format_dialog import RADIO, FormatDialog

KEEP = "tape_minutes"


def _pixmap(im) -> QPixmap:
    im = im.convert("RGBA")
    return QPixmap.fromImage(QImage(im.tobytes(), im.width, im.height, im.width * 4, QImage.Format.Format_RGBA8888).copy())


class TapeDialog(QDialog):
    """After exec(): .tapes, .folder, .ext (None: only what's printed) and .quality."""

    def __init__(self, plan, lib, name: str, folder="", parent=None):
        super().__init__(parent)
        self.plan, self.lib, self.start = plan, lib, str(folder)
        self.folder, self.ext, self.quality = Path(), None, None
        self.setWindowTitle("Make a real mixtape")
        self.resize(1060, 640)
        lay = QHBoxLayout(self)
        lay.setSpacing(18)
        left = QVBoxLayout()
        left.addWidget(QLabel("<h3 style='margin:0'>Which tape do you have?</h3>"))
        self.group = QButtonGroup(self)
        row = QHBoxLayout()
        for m in tape.LENGTHS:
            b = QRadioButton(f"{m} minutes")
            b.setStyleSheet(RADIO)
            b.setToolTip(f"{m // 2} minutes on each side")
            self.group.addButton(b, m)
            row.addWidget(b)
        row.addStretch(1)
        left.addLayout(row)
        self.sum = QLabel()
        self.sum.setWordWrap(True)
        left.addWidget(self.sum)
        self.list = QTreeWidget()
        self.list.setHeaderHidden(True)
        self.list.setColumnCount(2)
        self.list.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.list.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(0, self.list.header().ResizeMode.Stretch)
        self.list.header().setSectionResizeMode(1, self.list.header().ResizeMode.ResizeToContents)
        left.addWidget(self.list, 1)
        lay.addLayout(left, 2)
        right = QVBoxLayout()
        line = QHBoxLayout()
        lb = QLabel("&Name on the tape")
        self.name = QLineEdit(name)
        self.name.setMaxLength(120)
        lb.setBuddy(self.name)
        self.which = QComboBox()
        self.which.setToolTip("Look at another tape")
        line.addWidget(lb); line.addWidget(self.name, 1); line.addWidget(self.which)
        right.addLayout(line)
        self.card = FitImage(QSize(480, 290))
        right.addWidget(self.card, 5)
        labels = QHBoxLayout()
        self.labels = [FitImage(QSize(200, 96)) for _ in range(2)]
        for w in self.labels:
            labels.addWidget(w)
        right.addLayout(labels, 2)
        self.audio = QCheckBox("Save the audio for each side too")
        self.audio.setChecked(True)
        right.addWidget(self.audio)
        end = QHBoxLayout()
        end.addStretch(1)
        c = QPushButton("Cancel")
        c.setAutoDefault(False)
        c.clicked.connect(self.reject)
        self.go = QPushButton()
        self.go.setDefault(True)
        self.go.clicked.connect(self.accept)
        end.addWidget(c); end.addWidget(self.go)
        right.addLayout(end)
        lay.addLayout(right, 3)
        self._later = QTimer(self, singleShot=True, interval=250, timeout=self._draw)
        self.name.textChanged.connect(lambda _: self._later.start())
        self.which.currentIndexChanged.connect(lambda _: self._draw())
        self.group.idToggled.connect(lambda _m, on: on and self._split())
        self.audio.toggled.connect(self._button)
        self._button()
        kept = prefs.get(KEEP)
        self.group.button(kept if kept in tape.LENGTHS else 90).setChecked(True)

    def _button(self, *_):
        self.go.setText("Choose the format…" if self.audio.isChecked() else "Choose where to save it…")

    def _split(self):
        m = self.group.checkedId()
        t = self.tapes = tape.split(self.plan, self.lib, m, self.name.text())
        used = [s for s in t.sides if s.plan]
        text = (f"It fits on <b>one tape</b>, side{'s A and B' if len(used) > 1 else ' A only'}." if t.count == 1
                else f"You need <b>{t.count} tapes</b>, sides A to {used[-1].letter}.")
        text += " Where a side ends, the song plays to its end and the next one starts from its beginning."
        long = [s for s in used if s.too_long]
        if long:
            text += (f"<br><span style='color:#ffb454'>“{long[0].songs[0][0]}” is longer than a side, so it fades out when the side ends."
                     f"{' ' + str(len(long) - 1) + ' more like it.' if len(long) > 1 else ''}</span>")
        self.sum.setText(text)
        self.list.clear()
        for i, s in enumerate(t.sides):
            head = QTreeWidgetItem([(f"Tape {i // 2 + 1}, side " if t.count > 1 else "Side ") + s.letter, s.time])
            f = head.font(0); f.setBold(True); head.setFont(0, f); head.setFont(1, f)
            self.list.addTopLevelItem(head)
            for k, (title, artist) in enumerate(s.songs):
                it = QTreeWidgetItem([f"{k + 1}.  {title}" + (f"  ·  {artist}" if artist else "")])
                it.setToolTip(0, it.text(0))
                head.addChild(it)
        self.list.expandAll()
        self.which.blockSignals(True)
        self.which.clear()
        self.which.addItems([f"Tape {k + 1}" for k in range(t.count)])
        self.which.setVisible(t.count > 1)
        self.which.blockSignals(False)
        self._draw()

    def _draw(self):
        self.tapes.name = self.name.text().strip() or "Untitled mixtape"
        k = max(0, self.which.currentIndex())
        self.card.setPixmap(_pixmap(tape.jcard(self.tapes, k, marks=False)))
        for w, i in zip(self.labels, (2 * k, 2 * k + 1)):
            w.setPixmap(_pixmap(tape.label(self.tapes, i)))

    def accept(self):
        self._later.stop()
        self._draw()
        self.ext = self.quality = None
        if self.audio.isChecked():
            d = FormatDialog("Make a real mixtape", sum(s.seconds for s in self.tapes.sides), None, self)
            if not d.exec():
                return
            q = d.quality()
            self.ext, self.quality = d.format.ext, f"{d.format.key}:{q.id}"
        got = QFileDialog.getExistingDirectory(self, "Where should the mixtape's folder go?", self.start)
        if not got:
            return
        self.folder = Path(got)
        prefs.set(KEEP, self.tapes.minutes)
        super().accept()
