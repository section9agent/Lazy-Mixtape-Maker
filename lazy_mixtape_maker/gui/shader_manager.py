"""Shader library: manage and preview the visuals (built in and downloaded from Shadertoy)."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ..video import AudioTexture
from ..visuals import Shader, ShaderError, ShaderLibrary, shader_to_json, source_of
from .dialogs import AddVisualDialog, EditShaderDialog
from ..remix import reacts_to_audio
from .remix_studio import RemixStudio
from .fit import FitImage
from .lazy import VisualItem, WhenSeen, on_screen
from .workers import FrameWorker

ENERGY = (("calm", "Calm"), ("mid", "Medium"), ("high", "Intense"))
KINDS = (("all", "All visuals"), ("shadertoy", "Shadertoy"), ("milkdrop", "MilkDrop"), ("jaguar", "Jaguar CD VLM"))
ORIGINS = {"builtin": "Built in", "pasted": "Pasted code", "file": "Imported file", "shadertoy-json": "Shadertoy JSON", "shadertoy-zip": "Shadertoy ZIP",
           "shadertoy-api": "Shadertoy link", "remix": "Remix"}


class CodeDialog(QDialog):
    def __init__(self, sh: Shader, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Code — {sh.name}")
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setStyleSheet("font-family: monospace")
        if sh.passes:
            parts = []
            for p in sh.passes:
                ins = ", ".join(f"iChannel{c} = {k}" for c, k in sorted(p.get("inputs", {}).items()))
                parts.append(f"// ===== {p['name']}{('  (' + ins + ')') if ins else ''} =====\n{p['code']}")
            box.setPlainText("\n\n".join(parts))
        else:
            box.setPlainText(sh.source)
        lay.addWidget(box)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        bb.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        lay.addWidget(bb)


class MilkPresetDialog(QDialog):
    """View a MilkDrop preset's text, and for your own presets, rename and edit it."""

    def __init__(self, shaders: ShaderLibrary, sh: Shader, parent=None):
        super().__init__(parent)
        self.shaders, self.sh = shaders, sh
        self.saved = False
        self.setWindowTitle(f"{'View' if sh.builtin else 'View / Edit'} preset — {sh.name}")
        self.resize(780, 640)
        lay = QVBoxLayout(self)
        nrow = QHBoxLayout()
        nrow.addWidget(QLabel("Name"))
        self.name = QLineEdit(sh.name)
        self.name.setReadOnly(sh.builtin)
        nrow.addWidget(self.name, 1)
        lay.addLayout(nrow)
        self.text = QPlainTextEdit(sh.source)
        self.text.setReadOnly(sh.builtin)
        self.text.setStyleSheet("font-family: monospace")
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        lay.addWidget(self.text, 1)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setStyleSheet("color:#ff6b6b")
        lay.addWidget(self.msg)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.reject)
        if not sh.builtin:
            b = bb.addButton("Save changes", QDialogButtonBox.ButtonRole.AcceptRole)
            b.clicked.connect(self._save)
        lay.addWidget(bb)

    def _save(self):
        try:
            if self.text.toPlainText() != self.sh.source:
                self.shaders.update_code(self.sh.id, self.text.toPlainText())
            new = self.name.text().strip()
            if new and new != self.sh.name:
                self.shaders.rename(self.sh.id, new)
        except (ShaderError, ValueError, OSError) as e:
            self.msg.setText(f"Not saved:\n{e}")
            return
        self.saved = True
        self.accept()


class ShaderManager(WhenSeen, QWidget):
    """List of every visual with a live, animated preview and the tools to look after them."""
    changed = Signal()                 # something was added, removed or renamed
    use_clicked = Signal(str)          # "use this one" (shader id)

    def __init__(self, shaders: ShaderLibrary, thumbs, use_label: str = "", parent=None):
        super().__init__(parent)
        self.shaders, self.thumbs = shaders, thumbs
        self._busy = False
        self._t0 = time.monotonic()
        self._offset = 0.0
        self._frame_no = 0
        self.worker: FrameWorker | None = None
        self._items: dict = {}
        self._rev = None
        self._fake_audio = AudioTexture(None)

        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        left.addWidget(QLabel("<b>Shader library</b> — stored on this computer, works offline"))
        krow = QHBoxLayout()
        krow.addWidget(QLabel("Show"))
        self.kind = QComboBox()
        for k, v in KINDS:
            self.kind.addItem(v, k)
        self.kind.setToolTip("Shadertoy shaders, MilkDrop presets, the Jaguar CD's Virtual Light Machine, or all of them.")
        krow.addWidget(self.kind, 1)
        left.addLayout(krow)
        self.list = QListWidget()
        self.list.setIconSize(QSize(96, 54))
        self.list.setSpacing(2)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add from Shadertoy…")
        self.b_milk = QPushButton("Add MilkDrop…")
        self.b_milk.setToolTip("Browse the MilkDrop preset pack, or import .milk files.")
        self.b_remove = QPushButton("Remove")
        self.b_builtins = QPushButton("Built-in ▾")
        self.b_builtins.setToolTip("Remove the built-in visuals you don't want (they're never picked for a mix), "
                                   "or bring them back.")
        bm = QMenu(self.b_builtins)
        for label, fam in (("Remove all built-in Shadertoy-style visuals", "shadertoy"),
                           ("Remove all built-in MilkDrop presets", "milkdrop"),
                           ("Remove all built-in Jaguar CD VLM effects", "jaguar"),
                           ("Remove every built-in visual", "all")):
            bm.addAction(label, lambda fam=fam: self.remove_builtins(fam))
        bm.addSeparator()
        bm.addAction("Bring back the built-in visuals", self.restore_builtins)
        self.b_builtins.setMenu(bm)
        self.b_export = QPushButton("Export…")
        for b in (self.b_add, self.b_milk, self.b_export, self.b_remove):
            row.addWidget(b)
        row2_extra = self.b_builtins
        left.addLayout(row)
        row2 = QHBoxLayout()
        self.b_backup = QPushButton("Back up all…")
        self.b_backup.setToolTip("Save every visual you added (with their textures and clips) into one file.")
        self.b_files = QPushButton("Import ZIP / files…")
        self.b_files.setToolTip("Add shaders from files: the ZIPs you download from Shadertoy (with the Shadertoy browser "
                                "extension's Export ZIP), Shadertoy .json files, .milk presets or .glsl code. You can "
                                "pick many at once, or drop them on this window.")
        self.b_restore = QPushButton("Import backup…")
        self.b_restore.setToolTip("Add back the visuals from a backup file.")
        row2.addWidget(self.b_files); row2.addWidget(self.b_backup); row2.addWidget(self.b_restore)
        row2.addWidget(row2_extra)
        left.addLayout(row2)
        lay.addLayout(left, 3)

        right = QVBoxLayout()
        self.screen = FitImage(QSize(192, 108))        # as big as there's room for (small screens: Steam Deck)
        self.screen.setMaximumSize(QSize(640, 360))
        self.screen.setText("Choose a visual to preview it")
        right.addWidget(self.screen, 1)
        ctl = QHBoxLayout()
        self.b_play = QPushButton("❚❚ Pause")
        self.b_restart = QPushButton("↺ Restart")
        ctl.addWidget(self.b_play); ctl.addWidget(self.b_restart); ctl.addStretch(1)
        self.b_use = QPushButton(use_label or "Use")
        self.b_use.setVisible(bool(use_label))
        ctl.addWidget(self.b_use)
        right.addLayout(ctl)
        form = QFormLayout()
        self.name = QLineEdit()
        self.energy = QComboBox()
        for k, v in ENERGY:
            self.energy.addItem(v, k)
        self.energy.setToolTip("Used when the app picks visuals for you: calm ones suit quiet songs, intense ones loud songs.")
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.info.setOpenExternalLinks(True)
        self.info.setStyleSheet("color:#8b93a1")
        form.addRow("Name", self.name)
        form.addRow("Suits", self.energy)
        form.addRow(self.info)
        right.addLayout(form)
        self.b_code = QPushButton("View/Edit Code")
        self.b_remix = QPushButton("♪ Remix…")
        self.b_remix.setToolTip("Shader Remix Studio: make this visual react to the music (zoom, flash, colour, shake…).")
        self.b_media = QPushButton("Download missing files")
        self.b_media.setToolTip("Try to download the textures / clips this shader needs, and check the shader's folder for files you added.")
        self.b_folder = QPushButton("Open its folder")
        self.b_folder.setToolTip("The folder that holds this shader's own files.")
        crow = QHBoxLayout()
        crow.addWidget(self.b_code); crow.addWidget(self.b_remix); crow.addWidget(self.b_media); crow.addWidget(self.b_folder); crow.addStretch(1)
        right.addLayout(crow)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color:#ffb454")
        right.addWidget(self.warn)
        lay.addLayout(right, 4)

        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.list.currentItemChanged.connect(lambda *_: self._select())
        self.b_add.clicked.connect(self.add)
        self.b_milk.clicked.connect(self.add_milk)
        self.kind.currentIndexChanged.connect(lambda _: self.rebuild())
        self.b_remove.clicked.connect(self.remove)
        self.b_export.clicked.connect(self.export)
        self.b_code.clicked.connect(self.view_code)
        self.b_media.clicked.connect(self.get_media)
        self.b_remix.clicked.connect(self.remix)
        self.b_folder.clicked.connect(self.open_folder)
        self.b_backup.clicked.connect(self.backup)
        self.b_restore.clicked.connect(self.restore)
        self.b_files.clicked.connect(self.import_files)
        self.setAcceptDrops(True)
        self.b_play.clicked.connect(self._toggle)
        self.b_restart.clicked.connect(self._restart)
        self.b_use.clicked.connect(lambda: self.current() and self.use_clicked.emit(self.current().id))
        self.name.editingFinished.connect(self._rename)
        self.energy.activated.connect(self._set_energy)
        thumbs.updated.connect(self._thumb)
        self.rebuild()

    # ----------------------------------------------------------------- list
    def current(self) -> Shader | None:
        it = self.list.currentItem()
        return self.shaders.get(it.data(Qt.ItemDataRole.UserRole)) if it else None

    def refresh(self):
        self.rebuild()

    def rebuild(self, keep: str | None = None):
        keep = keep or (self.current().id if self.current() else None)
        self._busy = True
        self._stale, self._rev = False, self.shaders.rev
        self.list.blockSignals(True)
        self.list.clear()
        self._items = {}
        want = self.kind.currentData()
        for sh in self.shaders.all():
            if want in ("shadertoy", "milkdrop", "jaguar") and source_of(sh) != want:
                continue
            tag = dict(ENERGY).get(sh.energy, "")
            fam = "MilkDrop · " if sh.is_milk else "Jaguar CD VLM · " if sh.is_jaguar else ""
            it = self._items[sh.id] = VisualItem(
                sh, self.thumbs, f"{sh.name}{' ⚠' if sh.warnings else ''}\n{fam}{ORIGINS.get(sh.origin, sh.origin)}"
                f"{' · ' + sh.author if sh.author else ''} · {tag}"
                f"{' · ♪ reacts to music' if reacts_to_audio(sh) else ' · static'}", QSize(220, 60))
            self.list.addItem(it)
            if sh.id == keep:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._busy = False
        self._select()

    def _thumb(self, sid):
        it = self._items.get(sid)
        if it is not None and self.isVisible():
            self.list.update(self.list.indexFromItem(it))

    def _select(self):
        sh = self.current()
        self._busy = True
        self.name.setEnabled(bool(sh) and not sh.builtin)
        self.energy.setEnabled(bool(sh) and not sh.builtin)
        self.b_remove.setEnabled(bool(sh))
        self.b_remove.setToolTip("Remove this built-in visual from the library (Built-in ▾ brings it back)"
                                 if sh and sh.builtin else "Delete this visual from this computer")
        for b in (self.b_export, self.b_code, self.b_use, self.b_restart, self.b_play, self.b_remix):
            b.setEnabled(bool(sh))
        self.b_remix.setEnabled(bool(sh) and not sh.is_engine)
        self.b_remix.setToolTip("MilkDrop presets already react to the music." if sh and sh.is_milk else
                                "The Virtual Light Machine already reacts to the music." if sh and sh.is_jaguar else
                                "Shader Remix Studio: make this visual react to the music (zoom, flash, colour, shake…).")
        self.b_code.setText("View/Edit Preset" if sh and sh.is_milk else "View/Edit Code")
        if sh and sh.is_jaguar:                      # the original program, run as it is: no code to see or save
            self.b_code.setEnabled(False)
            self.b_export.setEnabled(False)
            self.b_code.setToolTip("The VLM effects are Jeff Minter's original Jaguar program, run in an emulated "
                                   "Jaguar: there's no code here to see or change.")
        else:
            self.b_code.setToolTip("")
        if sh:
            self.name.setText(sh.name)
            self.energy.setCurrentIndex(max(0, self.energy.findData(sh.energy)))
            bits = [ORIGINS.get(sh.origin, sh.origin)]
            if sh.is_milk:
                bits.insert(0, "MilkDrop preset" + (f" ({sh.category})" if sh.category else ""))
            if sh.is_jaguar:
                bits.insert(0, "Jaguar CD Virtual Light Machine (1995), run in an emulated Atari Jaguar")
            if sh.author:
                bits.append(f"by {sh.author}")
            if sh.passes:
                bits.append(f"{len(sh.passes) - (1 if sh.passes[0]['type'] == 'common' else 0)} passes")
            if sh.added:
                bits.append(f"added {sh.added[:10]}")
            text = " · ".join(bits)
            if sh.url:
                text += f'<br><a href="{sh.url}">{sh.url}</a>'
            self.info.setText(text)
            warns = list(sh.warnings)
            miss = sh.missing_media()
            if miss:
                warns.append(self.shaders.media_instructions(sh.id))
            self.warn.setText("\n".join(warns))
            self.b_media.setVisible(bool(miss))
            self.b_folder.setVisible(self.shaders.shader_folder(sh.id) is not None)
            self._restart()
        else:
            self.name.clear(); self.info.clear(); self.warn.clear()
            self.b_media.setVisible(False); self.b_folder.setVisible(False)
            self.screen.clear(); self.screen.setText("Choose a visual to preview it")
        self._busy = False

    # -------------------------------------------------------------- actions
    def add(self):
        dlg = AddVisualDialog(self.shaders, self)
        if dlg.exec() and dlg.added:
            self.rebuild(dlg.added.id)
            self.changed.emit()
            notes = list(dlg.added.warnings)
            if dlg.added.missing_media():
                notes.append(self.shaders.media_instructions(dlg.added.id))
            if notes:
                QMessageBox.information(self, "Lazy Mixtape Maker", "Added, with a note:\n\n" + "\n\n".join(notes))

    def add_milk(self):
        from .milk_browser import MilkBrowser
        dlg = MilkBrowser(self.shaders, self)
        dlg.exec()
        if dlg.added:
            want = self.kind.currentData()
            if want == "shadertoy":
                self.kind.setCurrentIndex(self.kind.findData("all"))
            self.rebuild(dlg.added[-1].id)
            self.changed.emit()

    def remix(self):
        sh = self.current()
        if not sh:
            return
        dlg = RemixStudio(self.shaders, sh, self)
        dlg.exec()
        if dlg.saved:
            self.thumbs.forget(dlg.saved.id)
            self.rebuild(dlg.saved.id)
            self.changed.emit()

    def get_media(self):
        sh = self.current()
        if not sh:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            left = self.shaders.fetch_missing_media(sh.id)
        finally:
            QApplication.restoreOverrideCursor()
        self._select()
        if left:
            QMessageBox.information(self, "Lazy Mixtape Maker", self.shaders.media_instructions(sh.id))
        else:
            self.changed.emit()
            QMessageBox.information(self, "Lazy Mixtape Maker", "Everything this shader needs is now on this computer.")

    def open_folder(self):
        sh = self.current()
        f = self.shaders.shader_folder(sh.id) if sh else None
        if f is not None:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(f)))

    def remove(self):
        sh = self.current()
        if not sh:
            return
        ask = (f"Remove the built-in visual “{sh.name}”? It won't be in the library or picked for a mix any more "
               "(a mix that already uses it keeps it). Built-in ▾ > Bring back the built-in visuals restores it."
               if sh.builtin else f"Remove “{sh.name}” from this computer?")
        if QMessageBox.question(self, "Lazy Mixtape Maker", ask) != QMessageBox.StandardButton.Yes:
            return
        self.shaders.remove(sh.id)
        self.thumbs.forget(sh.id)
        self.rebuild()
        self.changed.emit()

    def remove_builtins(self, family: str):
        from ..visuals import source_of
        ids = [s.id for s in self.shaders.all() if s.builtin and (family == "all" or source_of(s) == family)]
        if not ids:
            return
        if QMessageBox.question(self, "Lazy Mixtape Maker",
                                f"Remove {len(ids)} built-in visual{'s' if len(ids) != 1 else ''} from the library? "
                                "They won't be picked for a mix (a mix that already uses one keeps it). "
                                "Built-in ▾ > Bring back the built-in visuals restores them.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.shaders.remove_builtins(ids)
        self.rebuild()
        self.changed.emit()

    def restore_builtins(self):
        n = self.shaders.restore_builtins()
        self.rebuild()
        self.changed.emit()
        QMessageBox.information(self, "Lazy Mixtape Maker", f"{n} built-in visual{'s' if n != 1 else ''} brought back."
                                if n else "No built-in visuals have been removed.")

    def export(self):
        sh = self.current()
        if not sh:
            return
        d = str(QSettings().value("last_export_dir", ""))
        if sh.is_milk:
            path, _ = QFileDialog.getSaveFileName(self, "Export preset", str(Path(d) / (sh.name.replace("/", "-") + ".milk")),
                                                  "MilkDrop preset (*.milk)")
            if path:
                Path(path).write_text(sh.source, encoding="utf-8")
                folder = self.shaders.milk_files(sh)
                for name, f in folder.items():             # its own pictures go beside it
                    dst = Path(path).parent / name
                    if not dst.exists():
                        dst.write_bytes(f.read_bytes())
            return
        multi = bool(sh.passes)
        flt = "Shadertoy JSON (*.json)" if multi else "Shader code (*.glsl);;Shadertoy JSON (*.json)"
        path, chosen = QFileDialog.getSaveFileName(self, "Export visual", str(Path(d) / (sh.name.replace("/", "-") + (".json" if multi else ".glsl"))), flt)
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() == ".json" or multi:
            p.write_text(shader_to_json(sh), encoding="utf-8")
        else:
            p.write_text(sh.source, encoding="utf-8")

    def view_code(self):
        sh = self.current()
        if not sh:
            return
        dlg = (MilkPresetDialog if sh.is_milk else EditShaderDialog)(self.shaders, sh, self)
        dlg.exec()
        if dlg.saved:
            self.thumbs.forget(sh.id)
            self.rebuild(sh.id)
            self.changed.emit()

    def backup(self):
        d = str(QSettings().value("last_export_dir", ""))
        path, _ = QFileDialog.getSaveFileName(self, "Back up all visuals",
                                              str(Path(d) / time.strftime("LazyMixtapeMaker-visuals-%Y%m%d.lmmshaders")),
                                              "Shader backup (*.lmmshaders)")
        if not path:
            return
        try:
            n = self.shaders.backup(path)
        except OSError as e:
            QMessageBox.warning(self, "Lazy Mixtape Maker", f"Couldn't write the backup:\n{e}")
            return
        QMessageBox.information(self, "Lazy Mixtape Maker", f"Backed up {n} visual{'s' if n != 1 else ''}.")

    IMPORTABLE = (".zip", ".json", ".milk", ".glsl", ".frag", ".fs")

    def import_files(self, paths=None):
        """Add the shaders in ZIPs downloaded from Shadertoy, Shadertoy JSON, .milk presets or shader code."""
        if not paths:
            d = str(QSettings().value("last_shader_import_dir", ""))
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Import shaders", d, "Shaders (*.zip *.json *.milk *.glsl *.frag *.fs);;Shadertoy ZIP (*.zip);;"
                                           "Shadertoy JSON (*.json);;MilkDrop presets (*.milk);;All files (*)")
            if not paths:
                return
            QSettings().setValue("last_shader_import_dir", str(Path(paths[0]).parent))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            added, problems = self.shaders.import_files(paths)
        finally:
            QApplication.restoreOverrideCursor()
        if added:
            want = self.kind.currentData()
            if want != "all" and any(sh.kind != want for sh in added):
                self.kind.setCurrentIndex(self.kind.findData("all"))
            self.rebuild(added[-1].id)
            self.changed.emit()
        notes = []
        for sh in added:
            if sh.warnings:
                notes.append(f"\"{sh.name}\": " + " ".join(sh.warnings))
            if sh.missing_media():
                notes.append(f"\"{sh.name}\" is missing files it uses: " + self.shaders.media_instructions(sh.id))
        head = (f"Added {len(added)} visual{'s' if len(added) != 1 else ''}"
                + (": " + ", ".join(f"\"{s.name}\"" for s in added[:8]) + (" …" if len(added) > 8 else "") if added else "")
                + ".") if added else "Nothing was added."
        body = "\n\n".join(notes + ([("Couldn't use:\n" if added else "") + "\n".join(problems)] if problems else []))
        box = QMessageBox.information if added else QMessageBox.warning
        box(self, "Lazy Mixtape Maker", head + ("\n\n" + body if body else ""))

    def dragEnterEvent(self, e):
        urls = e.mimeData().urls() if e.mimeData().hasUrls() else []
        if any(u.isLocalFile() and u.toLocalFile().lower().endswith(self.IMPORTABLE) for u in urls):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()
                 if u.isLocalFile() and u.toLocalFile().lower().endswith(self.IMPORTABLE)]
        if paths:
            e.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.import_files(paths))

    def restore(self, path=None):
        if not path:
            d = str(QSettings().value("last_export_dir", ""))
            path, _ = QFileDialog.getOpenFileName(self, "Import a visuals backup", d,
                                                  "Shader backup (*.lmmshaders *.json)")
            if not path:
                return
        try:
            added, have = self.shaders.restore(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Lazy Mixtape Maker", f"Couldn't read that backup:\n{e}")
            return
        self.rebuild()
        self.changed.emit()
        QMessageBox.information(self, "Lazy Mixtape Maker",
                                f"Added {added} visual{'s' if added != 1 else ''}"
                                + (f"; {have} were already here." if have else "."))

    def _rename(self):
        sh = self.current()
        if self._busy or not sh or sh.builtin or not self.name.text().strip() or self.name.text().strip() == sh.name:
            return
        self.shaders.rename(sh.id, self.name.text())
        self.rebuild(sh.id)
        self.changed.emit()

    def _set_energy(self, _):
        sh = self.current()
        if self._busy or not sh or sh.builtin:
            return
        self.shaders.set_energy(sh.id, self.energy.currentData())
        self.rebuild(sh.id)
        self.changed.emit()

    # -------------------------------------------------------- live preview
    def _ensure_worker(self):
        if self.worker is None:
            self.worker = FrameWorker(480, 270, self)
            self.worker.frame.connect(self._frame)
            self.worker.unavailable.connect(lambda m: self.screen.setText("Live preview needs OpenGL 3.3.\n" + m[:200]))
            self.worker.failed.connect(lambda m, _t: self.screen.setText("Couldn't draw this visual:\n" + m[-300:]))
            self.worker.start()

    def _restart(self):
        self._offset = 0.0
        self._t0 = time.monotonic()
        self._frame_no = 0
        self._inflight = False
        if self.current() and self.isVisible():
            self._ensure_worker()
            self.timer.start()
            self.b_play.setText("❚❚ Pause")
            self._tick()

    def _toggle(self):
        if self.timer.isActive():
            self._offset += time.monotonic() - self._t0
            self.timer.stop()
            self.b_play.setText("▶ Play")
        else:
            self._t0 = time.monotonic()
            self.timer.start()
            self.b_play.setText("❚❚ Pause")

    def _tick(self):
        sh = self.current()
        if not sh or self.worker is None or not on_screen(self):
            return
        t = self._offset + (time.monotonic() - self._t0)
        self._frame_no += 1
        k, audio = self._frame_no, self._fake_audio

        def job(r):
            r.audio = audio
            r.last_t = -1.0
            r.update_audio(t)
            r.draw_shader(sh, t, k, 0)
            return r.composite(0.0)
        self.worker.submit(job, sh.id)

    def _frame(self, img, tag):
        sh = self.current()
        if sh and tag == sh.id:
            self.screen.setPixmap(QPixmap.fromImage(img))

    def showEvent(self, e):
        if self._rev != self.shaders.rev:              # (visuals that came with a session, say)
            self.rebuild()
        super().showEvent(e)
        if self.current():
            self._restart()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def shutdown(self):
        self.timer.stop()
        if self.worker:
            self.worker.stop()
            self.worker.wait(3000)
            self.worker = None
