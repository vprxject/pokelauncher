"""Instalar en Azahar un juego que tienes como .cia (descifrándolo antes si hace falta).

Pasos para el usuario: pulsar «Instalar en Azahar» y confirmar. Si el .cia está cifrado y
todavía no tiene el desencriptador, se le pide una vez (su .zip o su carpeta) y se
guarda en herramientas/CIA Decryptor para la próxima.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QMessageBox,
                               QProgressBar, QVBoxLayout)

from .. import cia, logs, procs
from ..config import DATA_DIR, Config, expand
from . import theme
from .widgets import Callout, button, label


def _gb(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB"


def _what(c: cia.CiaInfo) -> str:
    if c.kind == "update":
        return f"Actualización {c.version_text}"
    if c.kind == "dlc":
        return "Contenido descargable (DLC)"
    return "Juego"


class _InstallWorker(QThread):
    step = Signal(str, int, int)          # texto, hecho, total
    done = Signal(list)                   # [(CiaInfo, ok, mensaje)]

    def __init__(self, items: list[cia.CiaInfo], tool: Path | None, azahar: Path):
        super().__init__()
        self.items, self.tool, self.azahar = items, tool, azahar

    def run(self):
        results = []
        total = sum(2 if c.encrypted else 1 for c in self.items)
        n = 0
        for c in self.items:
            work = None
            try:
                target = c.path
                if c.encrypted:
                    self.step.emit(f"Descifrando: {_what(c).lower()}…", n, total)
                    target, work = cia.decrypt(c, self.tool)
                    n += 1
                self.step.emit(f"Instalando en Azahar: {_what(c).lower()}…", n, total)
                ok, msg = cia.install(target, self.azahar)
                n += 1
                results.append((c, ok, msg))
            except Exception as e:  # noqa: BLE001 - se enseña al usuario
                logs.log.exception("CIA: error con %s", c.path.name)
                results.append((c, False, str(e)))
                if c.kind == "game":
                    break                 # sin juego no tiene sentido seguir con lo demás
            finally:
                cia.cleanup(work)
        self.step.emit("Listo", total, total)
        self.done.emit(results)


class InstallDialog(QDialog):
    """Progreso de la instalación. Al cerrar, `results` tiene lo que ha pasado."""

    def __init__(self, title: str, items, tool, azahar, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Instalar en Azahar")
        self.setModal(True)
        self.setMinimumWidth(540)
        self.results: list = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        theme.dialog_glyph(self, lay, "download")
        lay.addWidget(label(title, "h1", wrap=True))
        self.text = label("Preparando…", "muted", wrap=True)
        lay.addWidget(self.text)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        lay.addWidget(self.bar)
        lay.addWidget(label("Puede tardar unos minutos. No cierres el launcher.", "caption",
                            wrap=True))
        self.worker = _InstallWorker(items, tool, azahar)
        self.worker.step.connect(self._step)
        self.worker.done.connect(self._done)
        self.worker.start()

    def _step(self, text: str, n: int, total: int):
        self.text.setText(text)
        self.bar.setRange(0, total * 10)
        # Cada paso no informa de su avance: se deja la barra «a medias» en el que está
        self.bar.setValue(n * 10 + (5 if n < total else 0))

    def _done(self, results: list):
        self.results = results
        self.accept()

    def reject(self):                     # no se puede cancelar a medias
        if not self.worker.isRunning():
            super().reject()


class DecryptorDialog(QDialog):
    """Pide el desencriptador una sola vez (su .zip o su carpeta)."""

    def __init__(self, game_title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Falta el desencriptador")
        self.setMinimumWidth(720)
        self.folder: Path | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        theme.dialog_glyph(self, lay, "lock", theme.WARN)
        lay.addWidget(label(f"Tu .cia de {game_title} está cifrado", "h1", wrap=True))
        lay.addWidget(label(
            "Azahar solo instala juegos descifrados, y PokeLauncher no trae ni enlaza nada para "
            "descifrarlos, porque esas herramientas llevan claves de la consola.", "muted",
            wrap=True))
        steps = Callout("info", "<b>Si ya tienes un desencriptador</b>, elige su .zip o su carpeta: "
                                "se guarda y se usa solo a partir de ahora.<br>"
                                "<b>Si no</b>, usa una copia de tu juego que ya esté descifrada.")
        lay.addWidget(steps)
        self.error = Callout("error", "")
        self.error.setVisible(False)
        lay.addWidget(self.error)
        row = QHBoxLayout()
        row.setSpacing(8)
        pick = button("Elegir el .zip", "folder", "primary")
        pick.clicked.connect(self.pick_zip)
        folder = button("Carpeta…", "folder", tip="Si ya lo tienes descomprimido")
        folder.clicked.connect(self.pick_folder)
        cancel = button("Cancelar")
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(folder)
        row.addWidget(pick)
        lay.addLayout(row)
        self.adjustSize()

    def pick_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, "Elegir el desencriptador", str(Path.home()),
                                              "Desencriptador (*.zip);;Todos (*.*)")
        if path:
            self._import(Path(path))

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Carpeta del desencriptador", str(Path.home()))
        if path:
            self._import(Path(path))

    def _import(self, source: Path):
        try:
            self.folder = cia.import_decryptor(source)
        except (OSError, ValueError) as e:
            self.error.set_text(str(e))
            self.error.setVisible(True)
            self.adjustSize()
            return
        self.accept()


def install_game(game, config: Config, running: dict, parent) -> bool:
    """Flujo completo desde la Biblioteca. Devuelve True si el juego quedó instalado."""
    info: cia.CiaInfo = game.cia
    emu = config.emulator("3ds")
    azahar = expand(emu.get("path", "")) if emu.get("path") else None
    if not azahar or not azahar.exists():
        QMessageBox.warning(parent, "Falta Azahar",
                            "No encuentro Azahar. Revisa su ruta en Ajustes › Emuladores.")
        return False
    if any(Path(p.program()).resolve() == azahar.resolve() for p in running.values()) or \
            procs.find(exe=azahar):
        QMessageBox.information(parent, "Azahar está abierto",
                                "Cierra Azahar (guarda antes la partida) y vuelve a pulsar "
                                "«Instalar en Azahar».")
        return False

    user_dir = config["azahar_user_dir"]
    extras = [c for c in cia.related(info, cia.find_cias(config["roms_dir"]))
              if not cia.installed(user_dir, c.title_id)]
    items = [info] + extras

    tool = None
    if any(c.encrypted for c in items):
        tool = cia.decryptor_dir(config)
        if not tool:
            dlg = DecryptorDialog(game.title, parent)
            if dlg.exec() != QDialog.Accepted or not dlg.folder:
                return False
            tool = dlg.folder

    need = cia.space_needed(items)
    free = min(cia.free_space(DATA_DIR), cia.free_space(expand(user_dir))) if user_dir \
        else cia.free_space(DATA_DIR)
    lines = [f"• {_what(c)} ({_gb(c.size)})" + ("  (cifrado: se descifra antes)"
                                                 if c.encrypted else "") for c in items]
    text = ("Se instalará en Azahar:\n\n" + "\n".join(lines) +
            f"\n\nNecesita unos {_gb(need)} libres (tienes {_gb(free)}). Tu .cia no se toca.")
    if free < need:
        QMessageBox.warning(parent, "Falta espacio", text + "\n\nLibera espacio y vuelve a "
                                                            "intentarlo.")
        return False
    if QMessageBox.question(parent, f"Instalar {game.title}", text + "\n\n¿Instalar ahora?") \
            != QMessageBox.Yes:
        return False

    dlg = InstallDialog(game.title, items, tool, azahar, parent)
    dlg.exec()
    results = dlg.results
    main_ok = any(c.kind == "game" and ok for c, ok, _ in results)
    if main_ok:
        extra_bad = [f"• {_what(c)}: {msg}" for c, ok, msg in results if not ok]
        extra_ok = [_what(c).lower() for c, ok, _ in results if ok and c.kind != "game"]
        msg = f"{game.title} ya está instalado. Ahora sale en la Biblioteca como cualquier juego."
        if extra_ok:
            msg += "\n\nTambién: " + ", ".join(extra_ok) + "."
        if extra_bad:
            msg += "\n\nNo se pudo instalar:\n" + "\n".join(extra_bad)
        QMessageBox.information(parent, "Instalado", msg)
    else:
        why = next((msg for c, ok, msg in results if c.kind == "game"), "Error desconocido.")
        QMessageBox.warning(parent, "No se pudo instalar",
                            f"{why}\n\nEn Ajustes › Diagnóstico › Registros tienes los detalles.")
    return main_ok
