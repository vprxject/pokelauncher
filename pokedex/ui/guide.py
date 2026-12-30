"""Guía rápida: sale sola la primera vez que se abre el launcher (y desde Ajustes › General)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QVBoxLayout

from .. import updates
from ..config import Config, expand
from . import icons, theme
from .util import open_in_explorer
from .widgets import button, card, label

# (pestaña o sitio, para qué sirve)
PLACES = [
    ("Randomizar", "Crea una versión random de tu juego. La original no se toca."),
    ("Combate online", "Uno crea la sala y pasa la invitación; el otro la pega y entra."),
    ("Ruleta", "Premios y castigos para tus lockes. Se aplican a tu partida."),
    ("Copias", "Una antes y otra después de jugar, para volver atrás. Están en «Ver copias»."),
]


class GuideDialog(QDialog):
    def __init__(self, config: Config, parent=None):
        super().__init__(parent)
        self.config = config
        self.changed = False                 # ha elegido otra carpeta de ROMs
        self.setWindowTitle("Guía rápida")
        theme.dark_title_bar(self)
        self.setMinimumWidth(700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 28, 32, 24)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(16)
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(48))
        head.addWidget(logo, 0, Qt.AlignVCenter)
        txt = QVBoxLayout()
        txt.setSpacing(2)
        txt.addWidget(label("Tus Pokémon, en un sitio", "display"))
        txt.addWidget(label("Los emuladores ya vienen puestos. Solo faltan tus juegos."
                            if updates.portable() else "Solo faltan tus juegos.", "muted"))
        head.addLayout(txt, 1)
        lay.addLayout(head)
        lay.addSpacing(22)

        start = card()
        sl = QVBoxLayout(start)
        sl.setContentsMargins(20, 16, 20, 18)
        sl.setSpacing(12)
        self.folder = label("", wrap=True)
        self.open_btn = button("Abrir la carpeta", "folder")
        self.open_btn.clicked.connect(self._open)
        self.pick_btn = button("Usar otra", tip="Elegir la carpeta donde ya tienes tus ROMs")
        self.pick_btn.clicked.connect(self._pick)
        row = self._step(sl, "1", self.folder)
        row.addWidget(self.open_btn, 0, Qt.AlignVCenter)
        row.addWidget(self.pick_btn, 0, Qt.AlignVCenter)
        self._step(sl, "2", label("Vuelve aquí: los juegos salen solos. Elige uno y pulsa <b>Jugar</b>.",
                                  wrap=True))
        lay.addWidget(start)
        lay.addSpacing(20)

        lay.addWidget(label("Qué más hay", "h2"))
        lay.addSpacing(10)
        for name, text in PLACES:
            line = QHBoxLayout()
            line.setSpacing(16)
            title = label(name, "h3")
            title.setFixedWidth(130)
            line.addWidget(title, 0, Qt.AlignTop)
            line.addWidget(label(text, "muted", wrap=True), 1, Qt.AlignTop)
            lay.addLayout(line)
            lay.addSpacing(8)
        lay.addSpacing(4)
        lay.addWidget(label("Los juegos de Switch necesitan las claves y el firmware de tu consola: si "
                            "los tienes en este PC, los encuentro yo. Si algo falla, mira en Ajustes › Diagnóstico.", "caption",
                            wrap=True))
        lay.addSpacing(18)
        foot = QHBoxLayout()
        foot.addWidget(label("La tienes siempre en Ajustes › General. Proyecto de fans, sin relación "
                             "con Nintendo, Game Freak ni The Pokémon Company.", "faint",
                             wrap=True), 1)
        ok = button("Empezar", variant="primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        foot.addWidget(ok)
        lay.addLayout(foot)
        self._refresh()

    @staticmethod
    def _step(lay: QVBoxLayout, number: str, text: QLabel) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        num = label(number, "step")
        num.setFixedWidth(20)
        row.addWidget(num, 0, Qt.AlignVCenter)
        row.addWidget(text, 1)
        lay.addLayout(row)
        return row

    def _refresh(self):
        roms = self.config["roms_dir"]
        ok = bool(roms) and expand(roms).is_dir()
        self.folder.setText(f"Mete tus ROMs en la carpeta <b>{expand(roms).name}</b>." if ok else
                            "Elige la carpeta donde tienes tus ROMs.")
        self.open_btn.setVisible(ok)
        self.pick_btn.setText("Usar otra" if ok else "Elegir carpeta")

    def _open(self):
        open_in_explorer(expand(self.config["roms_dir"]))

    def _pick(self):
        path = QFileDialog.getExistingDirectory(self, "Carpeta de ROMs", self.config["roms_dir"])
        if path:
            self.config["roms_dir"] = path
            self.config.save()
            self.changed = True
            self._refresh()
