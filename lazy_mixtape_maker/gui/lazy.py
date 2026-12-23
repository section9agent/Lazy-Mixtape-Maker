"""Doing the work only for what's on the screen.

With a couple of hundred songs in a mix, refreshing every tab after every change adds up: a drag has to do it dozens
of times a second. A panel that can't be seen just notes that it's out of date, and catches up when it's opened."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QListWidgetItem


def on_screen(w) -> bool:
    """False for a widget that's hidden, or whose window is minimised (Qt still calls that visible): then there's no
    point in drawing live pictures for it."""
    return w.isVisible() and not w.window().isMinimized()


class WhenSeen:
    """Mix-in for a panel (before its Qt class) that has a refresh() showing the current state. Connect signals to
    `touch` rather than to refresh(). Calling refresh() yourself always does the work."""

    _stale = False

    def seen(self) -> bool:
        """On the screen now? (In a window that isn't open at all, everything counts as seen: nothing would tell it
        to catch up.)"""
        return self.isVisible() or not self.window().isVisible()

    def touch(self, *_):
        if self.seen():
            self._stale = False
            self.refresh()
        else:
            self._stale = True

    def showEvent(self, e):                                    # noqa: N802
        if self._stale:
            self._stale = False
            self.refresh()
        super().showEvent(e)


class VisualItem(QListWidgetItem):
    """A visual in a list. Its picture is asked for when the item is really drawn, so a library of hundreds of
    visuals only loads (or draws) the ones that are looked at."""

    def __init__(self, shader, thumbs, text: str, size: QSize):
        super().__init__(text)
        self.shader, self.thumbs = shader, thumbs
        self.setData(Qt.ItemDataRole.UserRole, shader.id)
        self.setSizeHint(size)                                 # (known beforehand: the list needn't ask the picture)

    def data(self, role):
        if role == Qt.ItemDataRole.DecorationRole:
            return self.thumbs.icon(self.shader)
        return super().data(role)
