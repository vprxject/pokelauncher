"""Aviso de versión nueva y actualización con un clic."""
from __future__ import annotations

import html
import json
import os
import re

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                               QTextBrowser, QVBoxLayout)

from .. import __version__, logs, updates
from ..config import DATA_DIR, Config
from . import icons, theme
from .widgets import button, icon_button, label


def _mb(n: int) -> str:
    return f"{n / 1024 ** 2:.0f} MB" if n >= 1024 ** 2 else f"{max(n, 1) / 1024:.0f} KB"


class CheckWorker(QThread):
    found = Signal(object)        # Release | None
    failed = Signal(str)

    def __init__(self, config: Config):
        super().__init__()
        self.config = config

    def run(self):
        try:
            rel = updates.check(self.config)
            self.found.emit(rel if rel and updates.newer(rel.version) else None)
        except RuntimeError as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            logs.log.exception("Actualizaciones: fallo al comprobar")
            self.failed.emit(str(e))


class UpdateBanner(QFrame):
    """Franja bajo la cabecera: «Hay una versión nueva»."""
    update_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("callout", "info")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.PAD, 9, 18, 9)
        lay.setSpacing(10)
        self.ic = QLabel()
        self.ic.setPixmap(icons.pixmap("download", theme.BLUE, 17))
        lay.addWidget(self.ic)
        self.text = label("", rich=True)
        lay.addWidget(self.text, 1)
        self.notes_btn = button("Novedades", "info", "ghost")
        self.go_btn = button("Actualizar ahora", "download", "primary")
        self.go_btn.clicked.connect(self.update_clicked)
        close = icon_button("x", "Ahora no", "icon")
        close.clicked.connect(self._close)
        lay.addWidget(self.notes_btn)
        lay.addWidget(self.go_btn)
        lay.addWidget(close)
        self.release = None
        self.notes_btn.clicked.connect(self._notes)
        self.hide()

    def show_release(self, rel):
        self.release = rel
        asset, kind = updates.choose(rel)
        size = f", descarga de {_mb(asset.size)}" if asset else ""
        extra = "" if kind == "code" else " (incluye emuladores nuevos)"
        self.text.setText(f"<b>Hay una versión nueva: v{html.escape(rel.version)}.</b> "
                          f"<span style='color:{theme.MUTED}'>Tienes la v{__version__}{size}"
                          f"{extra}</span>")
        self.go_btn.setEnabled(asset is not None and updates.portable())
        if not updates.portable():
            self.go_btn.setToolTip("Desde el código se actualiza con git pull")
        self.show()
        if self.parentWidget():
            self.parentWidget().show()

    def _close(self):
        self.hide()
        if self.parentWidget():
            self.parentWidget().hide()

    def _notes(self):
        if self.release:
            NotesDialog(self.release, self).exec()


class NotesDialog(QDialog):
    def __init__(self, rel, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Novedades de la v{rel.version}")
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(14)
        lay.addWidget(label(f"Novedades de la v{rel.version}", "h1"))
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        view.setMarkdown(rel.notes or "_Sin notas._")
        lay.addWidget(view, 1)
        row = QHBoxLayout()
        web = button("Ver en GitHub", "external")
        web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(rel.page)))
        ok = button("Cerrar", variant="primary")
        ok.clicked.connect(self.accept)
        row.addWidget(web)
        row.addStretch(1)
        row.addWidget(ok)
        lay.addLayout(row)


class _DownloadWorker(QThread):
    progress = Signal(int, int)
    done = Signal(object, dict)     # carpeta nueva, metadatos
    failed = Signal(str)

    def __init__(self, asset, version: str):
        super().__init__()
        self.asset, self.version = asset, version

    def run(self):
        zip_path = DATA_DIR / "tmp" / self.asset.name
        try:
            updates.download(self.asset, zip_path,
                             lambda d, t: self.progress.emit(d, t))
            root, meta = updates.extract(zip_path, self.version)
            self.done.emit(root, meta)
        except Exception as e:  # noqa: BLE001
            logs.log.exception("Actualizaciones: fallo al descargar")
            self.failed.emit(str(e))
        finally:
            zip_path.unlink(missing_ok=True)


class DownloadDialog(QDialog):
    def __init__(self, asset, version: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Actualizar PokeLauncher")
        self.setMinimumWidth(520)
        self.root = None
        self.meta: dict = {}
        self.error = ""
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        theme.dialog_glyph(self, lay, "download")
        lay.addWidget(label(f"Descargando la v{version}", "h1"))
        self.text = label(f"0 de {_mb(asset.size)}", "muted")
        lay.addWidget(self.text)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, max(asset.size, 1))
        lay.addWidget(self.bar)
        self.worker = _DownloadWorker(asset, version)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _progress(self, done: int, total: int):
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done)
        self.text.setText(f"{_mb(done)} de {_mb(total)}")

    def _done(self, root, meta):
        self.root, self.meta = root, meta
        self.accept()

    def _failed(self, msg: str):
        self.error = msg
        self.reject()

    def reject(self):
        if not self.worker.isRunning():
            super().reject()


def start_update(window, release) -> bool:
    """Descarga, prepara y deja lista la actualización; luego cierra el launcher."""
    asset, kind = updates.choose(release)
    if not asset:
        QMessageBox.warning(window, "Actualizar", "Esta versión no tiene zip para descargar.")
        return False
    busy = []
    if window.running:
        busy.append("un juego abierto")
    if window.online_page.hosting():
        busy.append("la sala online abierta")
    if window.rando_page.busy():
        busy.append("el randomizer trabajando")
    if busy:
        QMessageBox.information(window, "Actualizar",
                                "Antes de actualizar cierra " + " y ".join(busy) + ".")
        return False
    what = ("Solo cambia el launcher: tus emuladores se quedan como están."
            if kind == "code" else
            "Esta versión trae emuladores o Python nuevos: se actualizan solos, sin instalar "
            "nada.")
    if QMessageBox.question(
            window, "Actualizar PokeLauncher",
            f"Se descarga la v{release.version} ({_mb(asset.size)}). {what}\n\n"
            "Tus partidas, ROMs, ajustes y copias no se tocan. Al terminar, el launcher se cierra "
            "unos segundos y se vuelve a abrir.\n\n¿Actualizar ahora?") != QMessageBox.Yes:
        return False
    dlg = DownloadDialog(asset, release.version, window)
    dlg.exec()
    if not dlg.root:
        QMessageBox.warning(window, "No se pudo actualizar",
                            dlg.error or "La descarga se ha cancelado.")
        return False
    try:
        updates.launch_apply(dlg.root, dlg.meta.get("kind", kind), release.version, os.getpid())
    except OSError as e:
        QMessageBox.warning(window, "No se pudo actualizar", str(e))
        return False
    window.quit_for_update()
    return True


def show_result(parent):
    """Al arrancar tras actualizar: avisa de cómo ha ido."""
    f = DATA_DIR / "tmp" / "actualizado.json"
    if not f.exists():
        return
    try:
        r = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        r = {}
    f.unlink(missing_ok=True)
    if r.get("ok"):
        QMessageBox.information(parent, "Actualizado",
                                f"PokeLauncher se ha actualizado a la v{r.get('to')}. "
                                "Las novedades están en CHANGELOG.md.")
    elif r:
        err = re.sub(r"[A-Za-z]:\\\\Users\\\\[^\\\\]+", "%USERPROFILE%", r.get("error", ""))
        QMessageBox.warning(parent, "No se pudo actualizar",
                            f"Sigues con la v{r.get('from')}: no se ha cambiado nada.\n\n{err}\n\n"
                            "Detalles en data/logs/actualizacion.log.")
