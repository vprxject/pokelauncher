"""Página «Diagnóstico» de Ajustes: comprueba todo y deja copiar un informe."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget)

from .. import diagnostics as diag
from .. import logs
from . import icons, theme
from .pkhex_dialogs import run_async
from .util import open_in_explorer
from .widgets import button, chip, label

STATUS_ICON = {diag.OK: ("check", theme.GREEN), diag.INFO: ("info", theme.BLUE),
               diag.WARN: ("warn", theme.WARN), diag.ERROR: ("x", theme.DANGER)}


class DiagnosticsPage(QWidget):
    def __init__(self, config, games=(), tool_dirs=(), parent=None):
        super().__init__(parent)
        self.config = config
        self.games = list(games)
        self.tool_dirs = list(tool_dirs)
        self.checks: list[diag.Check] = []
        self.running = False

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 20)
        root.setSpacing(0)
        root.addWidget(label("Diagnóstico", "h1"))
        root.addSpacing(4)
        root.addWidget(label("Comprueba emuladores, randomizer, PKHeX, partidas y conexión. Si algo "
                             "falla, copia el informe y pásalo.", "muted", wrap=True))
        root.addSpacing(14)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.run_btn = button("Comprobar", "refresh", "primary")
        self.run_btn.clicked.connect(self.start)
        self.copy_btn = button("Copiar informe", "copy")
        self.copy_btn.clicked.connect(self.copy_report)
        self.copy_btn.setEnabled(False)
        logs_btn = button("Registros", "folder", tip="Abrir la carpeta data/logs")
        logs_btn.clicked.connect(self.open_logs)
        bar.addWidget(self.run_btn)
        bar.addWidget(self.copy_btn)
        bar.addWidget(logs_btn)
        bar.addStretch(1)
        self.summary = QHBoxLayout()
        self.summary.setSpacing(6)
        bar.addLayout(self.summary)
        root.addLayout(bar)
        root.addSpacing(12)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.list = QVBoxLayout(self.body)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(0)
        self.list.addWidget(label("Pulsa «Comprobar» para revisar todo.", "faint"))
        self.list.addStretch(1)
        self.scroll.setWidget(self.body)
        root.addWidget(self.scroll, 1)
        self.copied = label("", "caption")
        root.addWidget(self.copied)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.checks and not self.running:
            self.start()

    # --- ejecución -----------------------------------------------------------------------------
    def start(self):
        if self.running:
            return
        self.running = True
        self.run_btn.setEnabled(False)
        self.run_btn.setText("Comprobando…")
        self.copy_btn.setEnabled(False)
        self.copied.setText("")
        self._clear()
        self.list.addWidget(label("Comprobando… (leer las partidas puede tardar unos segundos)",
                                  "muted"))
        self.list.addStretch(1)
        run_async(self, lambda: diag.run(self.config, self.games, self.tool_dirs),
                  self._done, self._failed)

    def _done(self, checks):
        self.running = False
        self.checks = checks
        self.run_btn.setEnabled(True)
        self.run_btn.setText("Volver a comprobar")
        self.copy_btn.setEnabled(True)
        self._render()

    def _failed(self, message):
        self.running = False
        self.run_btn.setEnabled(True)
        self.run_btn.setText("Comprobar")
        self._clear()
        self.list.addWidget(label(f"No se pudo hacer el diagnóstico: {message}", wrap=True))
        self.list.addStretch(1)

    # --- pintar -------------------------------------------------------------------------------
    def _clear(self):
        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        while self.summary.count():
            item = self.summary.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _render(self):
        self._clear()
        s = diag.summary(self.checks)
        if s[diag.ERROR]:
            self.summary.addWidget(chip(f"{s[diag.ERROR]} error{'es' * (s[diag.ERROR] != 1)}", "danger"))
        if s[diag.WARN]:
            self.summary.addWidget(chip(f"{s[diag.WARN]} aviso{'s' * (s[diag.WARN] != 1)}", "warn"))
        if not s[diag.ERROR] and not s[diag.WARN]:
            self.summary.addWidget(chip("Todo bien", "ok"))
        group = None
        for c in self.checks:
            if c.group != group:
                group = c.group
                if self.list.count():
                    self.list.addSpacing(20)
                self.list.addWidget(label(group, "h2"))
                self.list.addSpacing(2)
            self.list.addWidget(self._row(c))
        self.list.addStretch(1)

    def _row(self, c: diag.Check) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 7, 0, 7)
        h.setSpacing(10)
        name, color = STATUS_ICON[c.status]
        ic = QLabel()
        ic.setPixmap(icons.pixmap(name, color, 16))
        ic.setFixedWidth(18)
        h.addWidget(ic, 0, Qt.AlignTop)
        title = label(c.name, "h3")
        title.setFixedWidth(200)
        title.setWordWrap(True)
        h.addWidget(title, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        detail = label(logs.anonymize(c.detail) or "—", "muted", wrap=True)
        detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        col.addWidget(detail)
        if c.hint and c.status in (diag.WARN, diag.ERROR):
            col.addWidget(label(c.hint, "caption", wrap=True))
        h.addLayout(col, 1)
        return w

    # --- acciones -----------------------------------------------------------------------------
    def copy_report(self):
        if not self.checks:
            return
        QGuiApplication.clipboard().setText(diag.report(self.checks))
        self.copied.setText("Informe copiado. Pégalo donde quieras (no lleva tu nombre de usuario "
                            "ni tu IP).")

    def open_logs(self):
        logs.LOG_DIR.mkdir(parents=True, exist_ok=True)
        open_in_explorer(logs.LOG_DIR)
