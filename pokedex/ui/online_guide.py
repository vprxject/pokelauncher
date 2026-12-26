"""Ventana de la guía del online de 3DS: una solución cada vez, que cambia según lo que falle."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ..online_guide import Context, Guide, Step, build
from . import theme
from .widgets import Callout, button, card, icon_button, label


class OnlineGuideDialog(QDialog):
    """`chosen` avisa de la acción pulsada; quien la abre decide y llama a show_cause() o accept()."""
    chosen = Signal(str)

    def __init__(self, why: str, context: Context, start: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Arreglar la conexión")
        theme.dark_title_bar(self)
        self.setFixedWidth(620)
        self.why = why
        self.context = context
        self.index = 0
        self.busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 28, 32, 24)
        lay.setSpacing(0)
        self.title = label("", "display", wrap=True)
        self.text = label("", "muted", wrap=True)
        lay.addWidget(self.title)
        lay.addSpacing(6)
        lay.addWidget(self.text)
        lay.addSpacing(18)
        self.said = Callout("info", "")
        lay.addWidget(self.said)
        self.said_gap = QWidget()
        self.said_gap.setFixedHeight(12)
        lay.addWidget(self.said_gap)
        self.box = card()
        self.box_lay = QVBoxLayout(self.box)
        self.box_lay.setContentsMargins(20, 16, 20, 18)
        self.box_lay.setSpacing(0)
        self.content: QWidget | None = None
        lay.addWidget(self.box)
        lay.addSpacing(18)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.back_btn = button("Anterior", variant="ghost")
        self.back_btn.clicked.connect(lambda: self._go(self.index - 1))
        self.next_btn = button("No me sirve, ver otra")
        self.next_btn.clicked.connect(lambda: self._go(self.index + 1))
        self.main_btn = button("Comprobar", variant="primary")
        self.main_btn.setDefault(True)
        self.main_btn.clicked.connect(lambda: self._choose(self.step.action))
        foot.addWidget(self.back_btn)
        foot.addStretch(1)
        foot.addWidget(self.next_btn)
        foot.addWidget(self.main_btn)
        lay.addLayout(foot)
        self.guide: Guide = build(why, context)
        self.say("", "")
        ids = [s.id for s in self.guide.steps]
        self._go(ids.index(start) if start in ids else 0)

    @property
    def step(self) -> Step:
        return self.guide.steps[self.index]

    # --- lo que cambia -------------------------------------------------------------------------
    def show_cause(self, why: str, context: Context):
        """Tras volver a probar: dice si sigue igual o si ahora el problema es otro."""
        was, step = self.why, self.step.id
        self.why, self.context = why, context
        self.guide = build(why, context)
        self.set_busy(False)
        if why == was:
            self.say("warn", "Sigue igual. Repasa los pasos o prueba otra solución.")
            ids = [s.id for s in self.guide.steps]
            self._go(ids.index(step) if step in ids else 0, keep=True)
        else:
            self.say("info", "Ha cambiado algo: ahora el problema es otro. Sigue estos pasos.")
            self._go(0, keep=True)

    def say(self, kind: str, text: str):
        self.said.setVisible(bool(text))
        self.said_gap.setVisible(bool(text))
        if text:
            self.said.set_kind(kind)
            self.said.set_text(text)
        QTimer.singleShot(0, self._fit)

    def set_busy(self, busy: bool, text: str = "Comprobando…"):
        self.busy = busy
        for b in (self.main_btn, self.next_btn, self.back_btn):
            b.setEnabled(not busy)
        if self.content:
            self.content.setEnabled(not busy)
        self.main_btn.setText(text if busy else self.step.button)

    def _choose(self, action: str):
        if self.busy:
            return
        if action == "close":
            self.reject()
        else:
            self.chosen.emit(action)

    def _go(self, index: int, keep: bool = False):
        self.index = max(0, min(index, len(self.guide.steps) - 1))
        if not keep:
            self.say("", "")
        self.title.setText(self.guide.title)
        self.text.setText(self.guide.text)
        self.main_btn.setText(self.step.button)
        self.back_btn.setVisible(self.index > 0)
        self.next_btn.setVisible(self.index < len(self.guide.steps) - 1)
        self._draw()
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        self.layout().activate()
        self.setFixedHeight(self.layout().totalHeightForWidth(self.width())
                            if self.layout().hasHeightForWidth() else self.sizeHint().height())

    def _draw(self):
        if self.content:
            self.box_lay.removeWidget(self.content)
            self.content.hide()
            self.content.deleteLater()
        s = self.step
        self.content = QWidget()
        lay = QVBoxLayout(self.content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        total = len(self.guide.steps)
        if total > 1:
            lay.addWidget(label(f"Solución {self.index + 1} de {total}", "eyebrow"))
        lay.addWidget(label(s.title, "h2", wrap=True))
        for i, line in enumerate(s.lines, 1):
            row = QHBoxLayout()
            row.setSpacing(10)
            num = label(str(i), "step")
            num.setFixedWidth(20)
            row.addWidget(num, 0, Qt.AlignTop)
            row.addWidget(label(line, wrap=True, rich=True), 1)
            lay.addLayout(row)
            if s.values and i == 2:
                lay.addWidget(self._values(s))
        if s.router and self.context.router or s.extra:
            row = QHBoxLayout()
            row.setSpacing(8)
            if s.router and self.context.router:
                self.router_btn = button("Abrir mi router")
                self.router_btn.clicked.connect(self._open_router)
                row.addWidget(self.router_btn)
            if s.extra:
                self.extra_btn = button(s.extra[1])
                self.extra_btn.clicked.connect(lambda: self._choose(s.extra[0]))
                row.addWidget(self.extra_btn)
            row.addStretch(1)
            lay.addLayout(row)
        if s.note:
            lay.addWidget(label(s.note, "caption", wrap=True))
        self.box_lay.addWidget(self.content)

    @staticmethod
    def _values(s: Step) -> QWidget:
        w = card("inset")
        grid = QGridLayout(w)
        grid.setContentsMargins(14, 8, 8, 8)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(1, 1)
        for r, (name, value) in enumerate(s.values):
            grid.addWidget(label(name, "muted"), r, 0)
            v = label(f"<b>{value}</b>", rich=True)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(v, r, 1)
            copy = icon_button("copy", f"Copiar {value}")
            copy.clicked.connect(lambda _=False, t=value: QApplication.clipboard().setText(t))
            grid.addWidget(copy, r, 2)
        return w

    def _open_router(self):
        QDesktopServices.openUrl(QUrl(f"http://{self.context.router}/"))
