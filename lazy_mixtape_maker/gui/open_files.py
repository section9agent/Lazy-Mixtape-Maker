"""Files opened from outside: double-clicked, given on the command line, or handed over by another start of the app.

A file that's double-clicked while the app is open goes to that window. When the window can't take it now (it's rendering
something, or a dialog is open), the new start opens a window of its own."""
from __future__ import annotations

import getpass
import hashlib
import json
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from ..visuals import data_dir


def _name() -> str:
    try:
        who = getpass.getuser()
    except Exception:  # noqa: BLE001 - no user name on this system
        who = ""
    return "LazyMixtapeMaker-" + hashlib.sha1(f"{who}|{data_dir()}".encode()).hexdigest()[:16]


def hand_over(paths) -> bool:
    """Give the files to the app that's open already. True when it took them."""
    s = QLocalSocket()
    s.connectToServer(_name())
    if not s.waitForConnected(500):
        return False
    if sys.platform == "win32":                       # (otherwise its window may only blink in the taskbar)
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    s.write(json.dumps([str(Path(p).resolve()) for p in paths]).encode() + b"\n")
    s.flush()
    got = b""
    while b"\n" not in got and s.waitForReadyRead(4000):
        got += bytes(s.readAll())
    s.disconnectFromServer()
    return got.startswith(b"ok")


class FileInbox(QObject):
    """Listens for files from later starts of the app, and (macOS) for the ones the Finder opens with it."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self.server.listen(_name()):
            s = QLocalSocket()
            s.connectToServer(_name())
            if not s.waitForConnected(300):           # left behind by a crash (Linux, macOS); otherwise another window has it
                QLocalServer.removeServer(_name())
                self.server.listen(_name())
            s.abort()
        self.server.newConnection.connect(self._connected)
        QApplication.instance().installEventFilter(self)

    def busy(self) -> bool:
        w = self.win
        others = [w, getattr(w, "_studio", None), getattr(w, "_mashup", None)]
        return QApplication.activeModalWidget() is not None or any(getattr(o, "task", None) is not None for o in others)

    def _connected(self):
        while s := self.server.nextPendingConnection():
            s.readyRead.connect(lambda s=s: self._read(s))
            s.disconnected.connect(s.deleteLater)
            if s.canReadLine():
                self._read(s)

    def _read(self, s):
        if not s.canReadLine():
            return
        try:
            paths = [str(p) for p in json.loads(bytes(s.readLine()))]
        except (ValueError, TypeError):
            paths = []
        if s.state() != QLocalSocket.LocalSocketState.ConnectedState:
            return                                    # (it stopped waiting, and opened a window itself)
        take = bool(paths) and not self.busy()
        s.write(b"ok\n" if take else b"busy\n")
        s.flush()
        if take:
            QTimer.singleShot(0, lambda: self.win.open_from_outside(paths))

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.FileOpen and ev.file():
            path = ev.file()
            QTimer.singleShot(0, lambda: self.win.open_from_outside([path]))
            return True
        return False
