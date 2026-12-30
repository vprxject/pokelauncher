"""Preparar el locke antes de jugar: tipo, vidas, reglas y gimnasios.

Todo viene ya elegido (un Nuzlocke de cinco vidas con los gimnasios del juego), así que
normalmente basta con activar el panel. Los campos no se guardan hasta pulsar «Guardar».
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
                               QLineEdit, QMessageBox, QPlainTextEdit, QSpinBox,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..config import Config
from ..panel import games, state, store
from ..romscan import Game
from . import panel_draw, theme
from .dialogs import SettingsPage
from .panel_sheets import run_label
from .widgets import Callout, Combo, ToggleSwitch, button, short_title

MEDAL_PX = 128


def medal_icon(i: int, image: QPixmap | None, size: int = 30) -> QIcon:
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    panel_draw.medal(p, size, size, size * .8, i, "si", image)
    p.end()
    return QIcon(pix)


class PanelSetupDialog(QDialog):
    def __init__(self, game: Game, config: Config, parent=None):
        super().__init__(parent)
        self.game, self.config = game, config
        self.run, note = store.active(config, game)
        self.setWindowTitle(f"Panel de locke de {short_title(game)}")
        theme.dark_title_bar(self)
        self.resize(760, 700)
        self.setMinimumSize(680, 480)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.page = QWidget()
        self.holder = QVBoxLayout(self.page)
        self.holder.setContentsMargins(0, 0, 0, 0)
        if note:
            self.holder.addWidget(Callout("warn", note))
        root.addWidget(self.page, 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(32, 12, 32, 18)
        foot.setSpacing(10)
        foot.addStretch(1)
        cancel = button("Cancelar")
        cancel.clicked.connect(self.reject)
        self.save_btn = button("Guardar", "check", "primary")
        self.save_btn.clicked.connect(self.save)
        foot.addWidget(cancel)
        foot.addWidget(self.save_btn)
        root.addLayout(foot)
        self.form: SettingsPage | None = None
        self.build()

    # --- formulario
    def build(self):
        s = self.run.s
        old, self.form = self.form, SettingsPage("Panel de locke", "Se pone junto al juego al pulsar "
                                                 "Jugar. Con Ctrl+Mayús+L lo escondes y lo recuperas.")
        f = self.form
        self.pictures: dict[int, QImage | None] = {}        # imágenes nuevas (None: la de siempre)

        f.section("Partida de locke")
        pick = QWidget()
        lay = QHBoxLayout(pick)
        lay.setContentsMargins(0, 0, 0, 0)
        self.runs = Combo()
        for path, data in store.list_runs(self.game.id):
            self.runs.addItem(run_label(data), str(path))
            if data["id"] == s["id"]:
                self.runs.setCurrentIndex(self.runs.count() - 1)
        self.runs.activated.connect(self._switch)
        new = button("Nueva")
        new.clicked.connect(self._new)
        drop = button("Quitar", variant="danger")
        drop.clicked.connect(self._drop)
        lay.addWidget(self.runs, 1)
        lay.addWidget(new)
        lay.addWidget(drop)
        f.row("Cuál", "Puedes tener varias en el mismo juego.", pick)
        self.name = QLineEdit(s["nombre"], placeholderText=short_title(self.game))
        self.name.setMaxLength(40)
        f.row("Nombre", "Lo que sale arriba en el panel.", self.name)
        self.kind = Combo()
        for key, text in state.KINDS.items():
            self.kind.addItem(text, key)
        self.kind.setCurrentIndex(self.kind.findData(s["tipo"]))
        self.kind.currentIndexChanged.connect(self._kind_changed)
        f.row("Tipo", "", self.kind)
        self.rival = QLineEdit(s["rival"]["nombre"], placeholderText="Nombre de tu rival")
        self.rival.setMaxLength(24)
        f.row("Rival", "Para el reto entre dos: el panel cuenta los combates.", self.rival)

        f.section("Vidas")
        self.total = QSpinBox()
        self.total.setRange(1, state.LIVES_MAX)
        self.total.setValue(s["vidas"]["total"])
        self.total.setFixedWidth(110)
        f.row("Cuántas", "Las que ya has perdido siguen perdidas.", self.total, wide=False)
        self.mode = Combo()
        for key, text in state.LIFE_MODES.items():
            self.mode.addItem(text, key)
        self.mode.setCurrentIndex(self.mode.findData(s["vidas"]["modo"]))
        f.row("Qué quita una", "", self.mode)
        self.alone = ToggleSwitch()
        self.alone.setChecked(s["confirmar_solo"])
        f.row("Dar por caído sin preguntar", "Cuando el panel vea que uno se ha debilitado. "
              "Si no, te lo pregunta.", self.alone, wide=False)

        f.section("Gimnasios y límite de nivel")
        self.how = Combo()
        pct = games.percent_of(self.game) if games.known(self._key()) else 0
        for key, text in (("actual", "Los que hay ahora"),
                          ("rom", f"Los de tu ROM randomizada ({pct:+d} %)"),
                          ("juego", "Los del juego original"),
                          ("8", "8 sin nombre"), ("16", "16 sin nombre"), ("0", "Ninguno")):
            if key == "rom" and not pct:
                continue
            if key != "juego" or games.known(self._key()):
                self.how.addItem(text, key)
        self.how.activated.connect(self._gyms_changed)
        f.row("Lista", f"El límite de cada uno es el nivel más alto de su equipo. Tu ROM cambia los "
              f"niveles de los entrenadores un {pct:+d} %, y ya está contado. Puedes cambiarlos aquí."
              if pct else "El límite de cada uno es el nivel más alto de su equipo en el juego "
              "original. En una ROM randomizada puede ser otro: cámbialo aquí.", self.how)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "Nombre", "Lugar", "Límite"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.AllEditTriggers)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        head = self.table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.setSectionResizeMode(QHeaderView.Stretch)
        for col, w in ((0, 56), (3, 80)):
            head.setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.setStyleSheet(
            f"QTableWidget {{ background: {theme.SURFACE}; border: none; }}"
            f"QTableWidget::item {{ padding: 0 8px; border-bottom: 1px solid {theme.BORDER}; }}"
            f"QHeaderView::section {{ background: {theme.SURFACE}; color: {theme.MUTED}; border: none; "
            "padding: 8px; text-align: left; }")
        f.lay.addWidget(self.table)
        self._fill_gyms(s["gimnasios"])

        f.section("Reglas")
        self.rules = QPlainTextEdit("\n".join(r["texto"] for r in s["reglas"]))
        self.rules.setPlaceholderText("Una por línea")
        self.rules.setFixedHeight(120)
        f.row("Las tuyas", "Una por línea. Se consultan en el panel, en «Más».", self.rules)
        f.finish()
        self._kind_changed(first=True)
        self.holder.addWidget(self.form, 1)
        if old:
            old.hide()
            old.deleteLater()

    def _key(self) -> str | None:
        return self.game.entry.key if self.game.entry else None

    def _kind_changed(self, *_, first: bool = False):
        kind = self.kind.currentData()
        self.rival.setEnabled(kind == "reto")
        # Las reglas de fábrica cambian con el tipo; las que hayas escrito tú, no
        if not first and self._rules() in (*state.RULES.values(), []):
            self.rules.setPlainText("\n".join(state.RULES[kind]))

    def _rules(self) -> list[str]:
        return [x.strip()[:120] for x in self.rules.toPlainText().splitlines() if x.strip()]

    def _gyms_changed(self):
        how = self.how.currentData()
        self.pictures.clear()
        self._fill_gyms(self.run.s["gimnasios"] if how == "actual" else games.gyms(self._key())
                        if how == "juego" else games.gyms(self._key(), games.percent_of(self.game))
                        if how == "rom" else games.blank_gyms(int(how)))

    def _fill_gyms(self, gyms: list[dict]):
        self.gyms = [dict(g) for g in gyms]
        t = self.table
        t.setRowCount(len(gyms))
        for i, g in enumerate(gyms):
            t.setRowHeight(i, 42)
            pic = QToolButton()
            pic.setProperty("variant", "ghost")
            pic.setIconSize(QSize(28, 28))
            pic.setCursor(Qt.PointingHandCursor)
            if g.get("tipo") != "liga":
                pic.setToolTip("Poner una imagen tuya a esta medalla")
                pic.clicked.connect(lambda _=False, i=i, b=pic: self._picture(i, b))
                own = QPixmap(str(store.medal_path(self.game.id, g["imagen"]))) if g.get("imagen") else None
                pic.setIcon(medal_icon(i, own if own and not own.isNull() else None))
            else:
                pic.setEnabled(False)
            t.setCellWidget(i, 0, pic)
            name = QTableWidgetItem(g["nombre"])
            if not g["nombre"]:
                name.setToolTip("Escribe un nombre si quieres")
            t.setItem(i, 1, name)
            t.setItem(i, 2, QTableWidgetItem(g["lugar"]))
            t.setItem(i, 3, QTableWidgetItem(str(g["limite"] or "")))
        t.setFixedHeight(42 * len(gyms) + t.horizontalHeader().sizeHint().height() + 4 if gyms else 0)

    def _picture(self, i: int, btn: QToolButton):
        if self.pictures.get(i) or self.gyms[i].get("imagen"):
            if QMessageBox.question(self, "Imagen de la medalla",
                                    "¿Quitar tu imagen y volver a la de siempre?") == QMessageBox.Yes:
                self.pictures[i] = None
                self.gyms[i]["imagen"] = ""
                btn.setIcon(medal_icon(i, None))
            return
        path, _ = QFileDialog.getOpenFileName(self, "Imagen de la medalla", "",
                                              "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not path:
            return
        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(self, "Imagen de la medalla",
                                "No se puede abrir esa imagen. Prueba con un PNG o un JPG.")
            return
        self.pictures[i] = img.scaled(MEDAL_PX, MEDAL_PX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        btn.setIcon(medal_icon(i, QPixmap.fromImage(self.pictures[i])))

    # --- varias partidas
    def _switch(self, _i: int):
        try:
            self.run, _ = store.open_run(Path(self.runs.currentData()))
            self.run.follow_levels(games.percent_of(self.game))
        except state.StateError as e:
            QMessageBox.warning(self, "Partida de locke", str(e))
        self.build()

    def _new(self):
        self.run = store.create(self.game, self.kind.currentData())
        self.build()

    def _drop(self):
        s = self.run.s
        box = QMessageBox(QMessageBox.Warning, "Quitar partida de locke",
                          f"Se quita «{run_label(s)}»: su equipo, sus medallas y su cementerio.\n\n"
                          "La partida del juego no se toca.", parent=self)
        box.addButton("Cancelar", QMessageBox.RejectRole)
        yes = box.addButton("Quitar", QMessageBox.DestructiveRole)
        theme.danger_box(box, yes)
        theme.dark_title_bar(box)
        box.exec()
        if box.clickedButton() is not yes:
            return
        store.delete(self.run)
        store.settings(self.config, self.game.id)["run"] = ""
        self.run, _ = store.active(self.config, self.game)
        self.build()

    # --- guardar
    def read_gyms(self) -> list[dict]:
        out = []
        for i, g in enumerate(self.gyms):
            cap = "".join(c for c in self.table.item(i, 3).text() if c.isdigit())
            out.append({**g, "nombre": self.table.item(i, 1).text().strip(),
                        "lugar": self.table.item(i, 2).text().strip(), "limite": int(cap or 0)})
        return out

    def save(self):
        # Quita el foco: si se estaba escribiendo en la tabla, así entra lo escrito
        self.save_btn.setFocus()
        gyms = self.read_gyms()
        folder = store.medal_path(self.game.id, "x").parent
        for i, img in self.pictures.items():
            if img is not None and i < len(gyms):
                gyms[i]["imagen"] = f"{self.run.s['id']}-{i + 1}.png"
                folder.mkdir(parents=True, exist_ok=True)
                if not img.save(str(folder / gyms[i]["imagen"]), "PNG"):
                    gyms[i]["imagen"] = ""
                    QMessageBox.warning(self, "Imagen de la medalla",
                                        "No se ha podido guardar la imagen. ¿Queda sitio en el disco?")

        def change(s: dict):
            v, total = s["vidas"], self.total.value()
            lost = v["total"] - v["quedan"]["valor"]
            if total != v["total"]:
                v["total"] = total
                v["quedan"] = state.fact(max(0, total - lost))
            v["modo"] = self.mode.currentData()
            s["nombre"], s["tipo"] = self.name.text().strip(), self.kind.currentData()
            s["confirmar_solo"] = self.alone.isChecked()
            s["rival"]["nombre"] = self.rival.text().strip()
            s["reglas"] = [{"texto": r, "activa": True} for r in self._rules()]
            before = s["gimnasios"]
            s["gimnasios"] = [{**state.new_gym(g), "imagen": g.get("imagen", ""),
                               "conseguido": before[i]["conseguido"] if i < len(before)
                               else state.fact(False)} for i, g in enumerate(gyms)]
        self.run.edit(change)
        store.choose(self.config, self.game.id, self.run)
        self.accept()
