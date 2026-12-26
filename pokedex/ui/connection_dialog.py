"""Al crear una sala de 3DS: ¿conexión automática o Radmin VPN?"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QVBoxLayout

from . import icons, theme
from .widgets import button, card, chip, label

RADMIN_STATE = {"on": ("Conectado en este PC", "ok"), "off": ("Instalado, sin conectar", "true"),
                "missing": ("Sin instalar", "true")}
OPTIONS = [
    ("iroh", "Automático", "Lo más fácil", [
        ("check", "No instalas nada ni tocas el router."),
        ("check", "Tu amigo solo pega la invitación."),
        ("warn", "Usa los servidores gratuitos de iroh: no siempre están disponibles y no hay garantías."),
        ("info", "Esos servidores ven vuestras IPs, pero no lo que jugáis: va cifrado. Tu amigo también "
                 "puede ver tu IP."),
    ], "Usar Automático"),
    ("radmin", "Radmin VPN", "Más complejo, pero muy fiable", [
        ("check", "Una vez montado, conecta casi siempre."),
        ("check", "No depende de los servidores de iroh."),
        ("warn", "Los dos tenéis que instalar Radmin VPN y entrar en la misma red."),
        ("info", "La primera vez lleva unos minutos y Windows te pide permiso."),
    ], "Usar Radmin VPN"),
]
COLORS = {"check": theme.GREEN, "warn": theme.WARN, "info": theme.BLUE}


class ConnectionDialog(QDialog):
    chosen = Signal(str, bool)          # ("iroh" o "radmin", usar siempre)

    def __init__(self, radmin: str = "missing", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Crear sala de 3DS")
        theme.dark_title_bar(self)
        self.setFixedWidth(780)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 28, 32, 24)
        lay.setSpacing(0)
        lay.addWidget(label("¿Cómo os conectáis?", "display"))
        lay.addSpacing(6)
        lay.addWidget(label("Solo eliges tú. La invitación ya lleva por dónde tiene que entrar tu amigo.",
                            "muted", wrap=True))
        lay.addSpacing(20)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.buttons = {}
        for key, title, sub, points, text in OPTIONS:
            box = card()
            col = QVBoxLayout(box)
            col.setContentsMargins(20, 18, 20, 20)
            col.setSpacing(10)
            head = QHBoxLayout()
            head.addWidget(label(title, "h1"))
            head.addStretch(1)
            head.addWidget(chip("Recomendado", "live") if key == "iroh"
                           else chip(*RADMIN_STATE[radmin]), 0, Qt.AlignVCenter)
            col.addLayout(head)
            col.addWidget(label(sub, "muted", wrap=True))
            col.addSpacing(4)
            for icon, line in points:
                r = QHBoxLayout()
                r.setSpacing(10)
                mark = QLabel()
                mark.setPixmap(icons.pixmap(icon, COLORS[icon], 17))
                mark.setFixedWidth(18)
                r.addWidget(mark, 0, Qt.AlignTop)
                r.addWidget(label(line, wrap=True), 1)
                col.addLayout(r)
            col.addStretch(1)
            col.addSpacing(8)
            b = self.buttons[key] = button(text, variant="primary" if key == "iroh" else None)
            b.setFixedHeight(44)
            b.clicked.connect(lambda _=False, k=key: self._choose(k))
            col.addWidget(b)
            row.addWidget(box, 1)
        self.buttons["iroh"].setDefault(True)
        lay.addLayout(row)
        lay.addSpacing(16)
        self.always = QCheckBox("Usar siempre la que elija ahora (se cambia en «Opciones de la sala»)")
        lay.addWidget(self.always)

    def showEvent(self, e):
        super().showEvent(e)
        self.setFixedHeight(self.layout().totalHeightForWidth(self.width()))

    def _choose(self, key: str):
        self.accept()
        self.chosen.emit(key, self.always.isChecked())
