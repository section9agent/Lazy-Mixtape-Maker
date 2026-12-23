"""run_task(): do a long job on a worker thread behind a progress dialog (shared by the windows)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from .workers import Worker

APP = "Lazy Mixtape Maker"


class TaskMixin:
    task = None

    def run_task(self, title, fn, on_done, on_fail=None):
        if self.task is not None:
            self.statusBar().showMessage("Please wait for the current job to finish.", 4000)
            return
        w = Worker(fn, self)
        dlg = QProgressDialog(title, "Cancel", 0, 1000, self)
        dlg.setWindowTitle(APP)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False); dlg.setAutoReset(False)
        dlg.setMinimumWidth(460)
        dlg.canceled.connect(w.cancel)
        w.progress.connect(lambda msg, f: (dlg.setLabelText(msg), dlg.setValue(int(max(0, min(1, f)) * 1000))))

        def finish():
            dlg.close(); dlg.deleteLater()
            self.task = None
            w.deleteLater()

        def ok(res):
            finish()
            try:
                on_done(res)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, APP, str(e))

        def bad(msg):
            finish()
            if on_fail and on_fail(msg):
                return
            QMessageBox.warning(self, APP, msg)

        w.finished_ok.connect(ok)
        w.failed.connect(bad)
        w.cancelled.connect(lambda: (finish(), self.statusBar().showMessage("Cancelled", 3000)))
        self.task = w
        dlg.setValue(0)
        w.start()


def saved_files(res: dict) -> str:
    """The video file(s) an export made, for its message."""
    files = res.get("videos") or [res["video"]]
    return files[0] if len(files) == 1 else f"in {len(files)} parts:\n" + "\n".join(files)


def size_first(win, path, seconds: float, vs, estimate, go) -> None:
    """Before rendering a video: work out how big it will be and, if it's more than one file may hold, say that it'll be
    saved in parts. Then go(rates). win: a window with run_task. estimate(cb, cancel) -> (bytes, rates)."""
    from .. import video
    if not video.worth_checking(seconds, vs):
        return go(None)

    def done(res):
        size, rates = res
        n, near = video.parts_for(size), size > video.LIMIT * .84
        if n > 1 or near:
            gb = f"{size / 1e9:.0f}" if size >= 9.95e9 else f"{size / 1e9:.1f}"
            box = QMessageBox(win)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(APP)
            if n > 1:
                box.setText(f"This video will be about {gb} GB, so it'll be saved in about {n} parts.")
                box.setInformativeText("A video file is kept under 4 GB, because many drives, players and websites can't take bigger ones. Each part starts with a new song:\n\n"
                                       f"{video.part_path(path, 1).name}\n{video.part_path(path, 2).name}" + ("\n…" if n > 2 else "")
                                       + "\n\nFor a single file, choose a smaller video size and export again.")
                b = box.addButton("Render it in parts", QMessageBox.ButtonRole.AcceptRole)
            else:
                box.setText(f"This video will be about {gb} GB, close to the 4 GB that one file may have.")
                box.setInformativeText("If it turns out bigger, it'll be saved in two parts, the second one starting with a new song.")
                b = box.addButton("Render it", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(b)
            box.exec()
            if box.clickedButton() is not b:
                return
        go(rates)
    win.run_task("Checking how big the video will be…", estimate, done)
