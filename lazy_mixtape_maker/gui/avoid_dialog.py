"""Mix > Never use…: transitions and effects the app must never pick by itself (when it makes a mix, or picks
a random video transition). Your own choices in the editors are never limited."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import effects as fxmod, prefs, transitions as vtr
from ..plan import TRANSITION_TYPES


def _groups():
    from .panels import TRANSITION_LABELS
    return [
        ("Song transitions (audio)", [(f"tr:{k}", TRANSITION_LABELS.get(k, k)) for k in TRANSITION_TYPES]),
        ("Effects", [(f"fx:{k}", v["label"]) for k, v in fxmod.EFFECT_TYPES.items()]),
        ("Video transitions (when set to Random)", [(f"vtr:{k}", vtr.LABELS[k]) for k in vtr.KEYS]),
    ]


class AvoidDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Never use…")
        self.resize(760, 640)
        lay = QVBoxLayout(self)
        note = QLabel("Tick what the app should never use when it makes a mix (Generate, New mix) or picks a random "
                      "video transition. It picks something else instead. You can still choose any of them yourself "
                      "in the editors. Applies to every mix; makes a difference the next time a mix is generated.")
        note.setWordWrap(True)
        lay.addWidget(note)
        inner = QWidget()
        il = QVBoxLayout(inner)
        self.boxes: dict[str, QCheckBox] = {}
        now = prefs.avoid()
        for title, items in _groups():
            g = QGroupBox(title)
            grid = QGridLayout(g)
            for i, (key, label) in enumerate(items):
                cb = QCheckBox(label)
                cb.setChecked(key in now)
                self.boxes[key] = cb
                grid.addWidget(cb, i // 2, i % 2)
            row = QHBoxLayout()
            for txt, val in (("None", False), ("All", True)):
                b = QPushButton(f"Tick {txt.lower()}" if val else "Clear")
                b.clicked.connect(lambda _=False, items=items, val=val: [self.boxes[k].setChecked(val) for k, _l in items])
                row.addWidget(b)
            row.addStretch(1)
            grid.addLayout(row, (len(items) + 1) // 2, 0, 1, 2)
            il.addWidget(g)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(inner)
        lay.addWidget(sc, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def chosen(self) -> set:
        return {k for k, cb in self.boxes.items() if cb.isChecked()}

    def accept(self):
        prefs.set_avoid(self.chosen())
        super().accept()
