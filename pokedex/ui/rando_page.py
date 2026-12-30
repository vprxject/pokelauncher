"""Pestaña «Randomizar»: elegir juego, configurar opciones y generar la ROM.

De izquierda a derecha: el juego, las opciones (presets, índice y todas las opciones seguidas) y
la ficha con el botón, lo que va pasando, la semilla y el registro.
"""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QElapsedTimer, QPointF, QProcess, QPropertyAnimation,
                            QRectF, Qt, QTimer, Signal)
from PySide6.QtGui import (QColor, QPainter, QPen, QPixmap, QPolygonF, QRegion, QTextCursor)
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QComboBox, QCompleter,
                               QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
                               QProgressBar, QScrollArea, QSizePolicy, QSlider, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from .. import logs, procs, rando_edit
from .. import randomizer as rnd
from ..config import Config
from ..romscan import Game
from ..panel.games import species as species_names
from . import icons, theme
from .util import open_in_explorer
from .rando_view import ask_name
from .widgets import (Callout, CategoryDelegate, Collapsible, Combo, CutPanel, GameListModel,
                      GameRowDelegate, SectionTitle, ToggleSwitch, button, card, cover_pixmap, divider, icon_button,
                      label, short_title, slab, subtitle)

CUSTOM = "Personalizado"
WARN_3DS = ("En 3DS la versión random <b>comparte partida</b> con la original en Azahar. Hay copias "
            "antes de jugar, pero no juegues las dos a la vez.")
PRESET_INFO = {
    "Suave": "Iniciales y salvajes al azar",
    "Nuzlocke": "Equilibrado, para tus lockes",
    "Caos total": "Todo aleatorio, suerte",
    CUSTOM: "Tus propias opciones",
}


# --- piezas -------------------------------------------------------------------------------
class PresetCard(QAbstractButton):
    """Un tramo de la tira de presets, cortado a 20° por donde se junta con el siguiente."""
    H, H_COMPACT = 76, 48

    def __init__(self, name: str, desc: str, first: bool, last: bool, parent=None):
        super().__init__(parent)
        self.name, self.desc = name, desc
        self.first, self.last = first, last
        self.compact = False             # ventana estrecha: solo el nombre
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(name)
        self.setAccessibleDescription(desc)
        self.setToolTip(desc)

    def set_desc(self, text: str):
        self.desc = text
        self.setToolTip(text)
        self.update()

    def shape(self, grow: float = 0) -> QPolygonF:
        return slab(-grow, 0, self.width() + 2 * grow, self.height(), left=not self.first,
                    right=not self.last)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # Los tramos se montan unos sobre otros: cada uno solo ocupa (y recibe clics en) lo suyo
        self.setMask(QRegion(self.shape(1.5).toPolygon()))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, ok = self.isChecked(), self.isEnabled()
        w, h = self.width(), self.height()
        shape = self.shape()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.SURFACE_3 if on else theme.SURFACE_2 if self.underMouse() and ok
                          else theme.SURFACE))
        p.drawPolygon(shape)
        cut = h * theme.CUT
        if on:                                       # la misma barra que la pestaña abierta
            bar = 6 * theme.CUT
            end = w - (0 if self.last else cut)
            p.setBrush(QColor(theme.ACCENT if ok else theme.BORDER_STRONG))
            p.drawPolygon(QPolygonF([
                QPointF(0 if self.first else bar, h - 6), QPointF(end + (0 if self.last else bar),
                                                                  h - 6),
                QPointF(end, h), QPointF(0, h)]))
        x = 18 if self.first else cut + (6 if self.compact else 10)
        room = w - x - (8 if self.last else cut)
        compact = self.compact
        p.setFont(theme.display_font(13 if compact else 15))
        p.setPen(QColor(theme.FAINT if not ok else theme.TEXT))
        box = QRectF(x, 0, room, h - 4) if compact else QRectF(x, 9, room, 20)
        p.drawText(box, Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(self.name, Qt.ElideRight, int(room)))
        if not compact:
            p.setFont(theme.text_font(13))
            p.setPen(QColor(theme.MUTED if ok else theme.FAINT))
            p.drawText(QRectF(x, 30, room, 34), Qt.TextWordWrap | Qt.AlignTop | Qt.AlignLeft,
                       self.desc)
        if self.property("kbd"):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.TEXT), 2))
            p.drawPolygon(slab(1.5, 1, w - 3, h - 2, left=not self.first, right=not self.last))


class PresetStrip(QWidget):
    """Coloca los presets montados unos sobre otros, con el corte paralelo."""
    GAP = 4

    def __init__(self, cards: list[PresetCard], parent=None):
        super().__init__(parent)
        self.cards = cards
        for c in cards:
            c.setParent(self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        compact = self.width() < 640
        h = PresetCard.H_COMPACT if compact else PresetCard.H
        self.setFixedHeight(h)
        lap = h * theme.CUT - self.GAP
        n = len(self.cards)
        each = (self.width() + lap * (n - 1)) / n
        for i, c in enumerate(self.cards):
            x = round(i * (each - lap))
            right = self.width() if i == n - 1 else round(i * (each - lap) + each)
            c.compact = compact
            c.setGeometry(x, 0, right - x, h)
            c.update()


class PercentSlider(QWidget):
    """Deslizador para porcentajes (niveles): muestra «Original» o «+10 %»."""

    def __init__(self, lo: int, hi: int, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(lo // 5, hi // 5)
        self.slider.setPageStep(2)
        self.slider.setMinimumWidth(90)
        self.slider.setMaximumWidth(170)
        self.slider.setCursor(Qt.PointingHandCursor)
        self.text = label("", "muted")
        self.text.setFixedWidth(58)
        self.text.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.text)
        self.valueChanged = self.slider.valueChanged
        self.slider.valueChanged.connect(self._show)
        self._show(0)

    def value(self) -> int:
        return self.slider.value() * 5

    def setValue(self, v: int):
        self.slider.setValue(int(v) // 5)
        self._show()

    def _show(self, *_):
        v = self.value()
        self.text.setText("Original" if v == 0 else f"{v:+d} %")
        neutral = v == 0
        if self.slider.property("neutral") != neutral:
            self.slider.setProperty("neutral", neutral)
            self.slider.style().unpolish(self.slider)
            self.slider.style().polish(self.slider)


class GensPicker(QWidget):
    """Botones de la 1.ª a la 7.ª: los marcados, en `value()`."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.buttons: dict[int, QToolButton] = {}
        for g in range(1, 8):
            b = QToolButton()
            b.setText(str(g))
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(30, 32)
            b.setAccessibleName(f"{g}.ª generación")
            b.setToolTip(f"{g}.ª generación")
            b.setStyleSheet(f"QToolButton {{ background: {theme.SURFACE_2}; color: {theme.MUTED}; "
                            "border: 2px solid transparent; font-weight: 600; padding: 0; }"
                            f"QToolButton:hover {{ color: {theme.TEXT}; }}"
                            f"QToolButton:focus {{ border-color: {theme.TEXT}; }}"
                            f"QToolButton:checked {{ background: {theme.ACCENT}; color: {theme.ON_ACCENT}; }}"
                            f"QToolButton:disabled {{ color: {theme.FAINT}; }}")
            b.toggled.connect(lambda _=False: self.changed.emit())
            lay.addWidget(b)
            self.buttons[g] = b

    def value(self) -> list[int]:
        return [g for g, b in self.buttons.items() if b.isChecked()]

    def set_value(self, gens):
        for g, b in self.buttons.items():
            b.setChecked(g in (gens or []))

    def set_last(self, last: int):
        """Solo se ven las generaciones que existen en el juego elegido."""
        for g, b in self.buttons.items():
            b.setVisible(g <= last)


class SpeciesCombo(QComboBox):
    """Elegir un Pokémon escribiendo parte del nombre o su número."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMaxVisibleItems(12)
        self.last = -1
        self.set_last(max(rnd.MAX_SPECIES.values()))
        search = self.completer()
        search.setCompletionMode(QCompleter.PopupCompletion)
        search.setFilterMode(Qt.MatchContains)
        search.setCaseSensitivity(Qt.CaseInsensitive)
        self.lineEdit().editingFinished.connect(self._tidy)

    def set_last(self, last: int):
        """Deja en la lista los que existen en el juego. Si el elegido no está, vuelve a «Al azar»."""
        if last == self.last:
            return
        keep, self.last = self.currentData() or 0, last
        before = self.blockSignals(True)
        self.clear()
        self.addItem("Al azar", 0)
        for n, name in enumerate(species_names()[1:last + 1], 1):
            self.addItem(f"{name}  {n:03d}", n)
        self.setCurrentIndex(max(0, self.findData(keep)))
        self.blockSignals(before)

    def _tidy(self):
        """Lo escrito a medias se cambia por el Pokémon que coincide o por el que había."""
        text = self.currentText().strip().lower()
        if text != self.itemText(self.currentIndex()).lower():
            i = next((i for i in range(self.count())
                      if text and text in (self.itemText(i).lower(), self.itemText(i).lower().split("  ")[0],
                                           str(self.itemData(i)))), self.currentIndex())
            self.setCurrentIndex(i)
        self.setEditText(self.itemText(self.currentIndex()))


class OptionRow(QWidget):
    """Fila de una opción: título y explicación a la izquierda, control a la derecha."""

    def __init__(self, opt: rnd.Opt, control: QWidget, parent=None):
        super().__init__(parent)
        self.opt = opt
        self.control = control
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        if opt.enabled_by:                       # dependiente: sangrado con guía
            guide = QFrame()
            guide.setFixedWidth(2)
            guide.setStyleSheet(f"background: {theme.SURFACE_4};")
            outer.addSpacing(6)
            outer.addWidget(guide)
            outer.addSpacing(16)
        lay = QHBoxLayout()
        lay.setContentsMargins(0, 11, 4, 11)
        lay.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = label(opt.label, wrap=True)
        self.caption = label("", "caption", wrap=True)
        text.addWidget(self.title)
        text.addWidget(self.caption)
        lay.addLayout(text, 1)
        # columna de controles de ancho fijo: todos alineados
        holder = QWidget()
        holder.setMinimumWidth(170 if isinstance(control, PercentSlider) else 0)
        holder.setMaximumWidth(270)
        holder.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        if isinstance(control, QComboBox):
            hl.addWidget(control, 1, Qt.AlignRight)
        elif isinstance(control, PercentSlider):
            hl.addWidget(control, 1)
        else:
            hl.addStretch(1)
            hl.addWidget(control)
        lay.addWidget(holder, 0, Qt.AlignVCenter)
        outer.addLayout(lay, 1)
        self.set_note("")

    def set_note(self, note: str):
        text = note or self.opt.tip
        self.caption.setText(text)
        self.caption.setVisible(bool(text))


# --- página ----------------------------------------------------------------------------------
def explain_error(err: str) -> str:
    """Traduce los errores típicos del randomizer."""
    if "EXTRA_MEMORY_NOT_AVAILABLE" in err:
        return "Java no tiene memoria suficiente para un juego de 3DS (hacen falta unos 4 GB libres)."
    if "Could not read source ROM" in err:
        return "No se puede leer la ROM original. ¿La has movido o la tiene abierta otro programa?"
    if "not writable" in err:
        return "No se puede escribir en la carpeta de randomizadas (Ajustes › Emuladores)."
    if "Invalid settings string" in err:
        return "La cadena de ajustes no es válida para este randomizer."
    if "available for trainers" in err or "Could not find a wild Species" in err:
        return ("No hay bastantes Pokémon para esa mezcla de opciones. Quita las opciones de tipos, "
                "«Solo Pokémon que puedes encontrar tú» o alguna generación marcada de menos.")
    if "starter" in err.lower() and ("valid" in err or "nough" in err or "available" in err):
        return ("Ningún Pokémon cumple todo lo que pides para los iniciales. Quita alguna condición "
                "o marca más generaciones.")
    if "Could not randomize Evolutions" in err:
        return "No sale un reparto de evoluciones con esas opciones. Prueba otra semilla o quita alguna condición."
    if "Could not save ROM" in err:
        return ("El randomizer ha hecho los cambios pero no ha podido guardar la ROM. "
                "El motivo exacto está en el registro: pásaselo a quien te ayude.")
    if "Could not load" in err:
        return "El randomizer no ha podido abrir esta ROM: " + err.split(";")[-1].strip()
    return err


class RunPanel(CutPanel):
    def cover_side(self) -> int:
        return max(120, min(self.width() - 2 * theme.PAD - 60, 264, self.window().height() - 590))


class RandomizerPage(QWidget):
    randomized = Signal(str, str)      # ruta de la ROM nueva y su nombre
    play_requested = Signal(str)

    def __init__(self, config: Config, parent=None):
        super().__init__(parent)
        self.config = config
        self.games: list[Game] = []
        self.names: dict[str, str] = {}      # el nombre de cada randomizada, por su ruta
        self.widgets: dict[str, QWidget] = {}
        self.rows: dict[str, OptionRow] = {}
        self.proc: QProcess | None = None
        self.pending: dict | None = None
        self.last_output: str | None = None
        self.last_string = ""
        self.preset_name = "Suave"
        self._loading = False
        self._fitted: Game | None = None
        self.editing: tuple[Game, Game] | None = None     # (la randomizada que se edita, su juego original)
        self.apply_edit = None           # lo pone la ventana principal: enseña los cambios y los aplica
        self.clock = QElapsedTimer()
        self.tick = QTimer(self, interval=500, timeout=self._update_progress)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_picker())
        root.addWidget(self._build_options(), 1)
        root.addWidget(self._build_run())
        self._apply_preset_values(rnd.preset_values("Suave", config), "Suave")

    # --- ① juego ----------------------------------------------------------------------
    def _build_picker(self) -> QWidget:
        frame = card()
        self.picker = frame
        frame.setFixedWidth(264)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(0, 22, 0, 0)
        lay.setSpacing(14)
        self.game_search = QLineEdit(placeholderText="Buscar juego")
        self.game_search.addAction(icons.icon("search", theme.MUTED), QLineEdit.LeadingPosition)
        self.game_search.setClearButtonEnabled(True)
        self.game_search.textChanged.connect(self._filter_games)
        box = QHBoxLayout()
        box.setContentsMargins(theme.PAD, 0, 16, 0)
        box.addWidget(self.game_search)
        lay.addLayout(box)

        self.game_model = GameListModel(self)
        self.game_list = QListView()
        self.game_list.setModel(self.game_model)
        self.game_list.setItemDelegate(GameRowDelegate(self.game_list))
        self.game_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.game_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.game_list.setMouseTracking(True)
        self.game_list.selectionModel().currentChanged.connect(lambda *_: self._on_game())
        lay.addWidget(self.game_list, 1)
        self.picker_empty = label("No hay juegos compatibles en tu biblioteca.\n"
                                  "El randomizer admite de la Gen I a la VII, Espada y Escudo.", "muted", wrap=True)
        self.picker_empty.setContentsMargins(theme.PAD, 0, 16, 0)
        self.picker_empty.setVisible(False)
        lay.addWidget(self.picker_empty)
        lay.addStretch(0)
        return frame

    def _suggest_name(self, g: Game, out: Path) -> str:
        """El que ya tenía si se sobrescribe; si no, «Escudo random 2», el primero libre."""
        if self.names.get(str(out)):
            return self.names[str(out)]
        used, n = {x.lower() for x in self.names.values()}, 1
        while f"{short_title(g)} random {n}".lower() in used:
            n += 1
        return f"{short_title(g)} random {n}"

    def set_games(self, games: list[Game]):
        keep = self.current_game().id if self.current_game() else None
        self.games = [g for g in games if not g.randomized and g.gen
                      and rnd.can_randomize(g)]
        self._filter_games(keep=keep)

    def _filter_games(self, *_, keep: str | None = None):
        if keep is None and self.current_game():
            keep = self.current_game().id
        text = self.game_search.text().strip().lower()
        shown = [g for g in self.games if not text or text in g.title.lower()]
        self.game_model.set_games(shown)
        self.picker_empty.setVisible(not self.games)
        self.game_list.setVisible(bool(self.games))
        if shown:
            row = next((i for i, g in enumerate(shown) if g.id == keep), 0)
            self.game_list.setCurrentIndex(self.game_model.index(row))
        self._on_game()

    def current_game(self) -> Game | None:
        if not hasattr(self, "game_list"):
            return None
        idx = self.game_list.currentIndex()
        return idx.data(GameListModel.GameRole) if idx.isValid() else None

    def _cover(self, g: Game):
        side = self.run_panel.cover_side()
        return cover_pixmap(g, side, side)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        wide = self.width() >= 1300
        self.picker.setFixedWidth(264 if wide else 228)
        self.run_panel.setFixedWidth(400 if wide else 330)
        for w in self.widgets.values():
            if isinstance(w, QComboBox):
                w.setFixedWidth(244 if wide else 216)
        self.sel_cover.setFixedHeight(self.run_panel.cover_side())
        self.refresh_cover()

    def refresh_cover(self):
        self.game_list.viewport().update()
        g = self.current_game()
        if g:
            self.sel_cover.setPixmap(self._cover(g))

    # --- editar una ya creada -----------------------------------------------------------
    def edit(self, made: Game, base: Game) -> bool:
        """Pone las opciones de una ROM ya creada para cambiarlas en ella misma."""
        if self.busy():
            return False
        self.game_search.clear()
        row = next((i for i, g in enumerate(self.game_model.games) if g.id == base.id), None)
        if row is None:
            return False
        self.game_list.setCurrentIndex(self.game_model.index(row))
        r = made.rando
        values = rando_edit.saved_values(r)
        self.string_edit.setPlainText("" if values else r.get("settings_string") or "")
        self.use_string.setChecked(not values)
        if values:
            strange = rando_edit.unknown_options(values)
            name = r.get("preset") or CUSTOM
            self._apply_preset_values({k: v for k, v in values.items() if k not in strange},
                                      name if name in rnd.PRESETS else CUSTOM)
        self.editing = (made, base)
        self.result.setVisible(False)
        self.result_row.setVisible(False)
        self.seed_edit.setText(str(r["seed"]))
        self._show_editing()
        return True

    def _show_editing(self):
        on = self.editing is not None
        self.edit_note.setVisible(on)
        self.seed_row.setEnabled(not on)            # con otra semilla cambiaría todo, también tus Pokémon
        self.seed_note.setText("Al editar se queda la misma semilla." if on else
                               "Misma semilla y mismas opciones dan la misma partida.")
        self.string_row.setEnabled(not on)
        self.go_btn.setText("Aplicar a esta ROM" if on else "Randomizar")
        if on:
            self.edit_note.set_text(
                f"Estás editando <b>{html.escape(self.editing[0].rom_path.stem)}</b>. Conserva tu partida, y antes de "
                "aplicar verás todo lo que cambia. "
                f"<a href='salir' style='color:{theme.TEXT}'>Dejar de editar</a>")
        self._refresh_go()

    def _stop_editing(self):
        if self.editing and not self.busy():
            self.editing = None
            self.seed_edit.setText(str(rnd.new_seed()))
            self._show_editing()

    def _on_game(self):
        g = self.current_game()
        if g and self.editing and g.id != self.editing[1].id:
            self._stop_editing()
        if g:
            self.sel_cover.setPixmap(self._cover(g))
            self.sel_title.setText(short_title(g))
            self.sel_sub.setText(subtitle(g))
        else:
            self.sel_cover.setPixmap(QPixmap())
            self.sel_title.setText("Elige un juego")
            self.sel_sub.setText("Los tienes en la lista de la izquierda.")
        sw = rnd.is_swsh(g)
        self.warn_3ds.setVisible(bool(g and (g.platform == "3ds" or sw)))
        if g and self.warn_3ds.isVisibleTo(self):
            self.warn_3ds.set_text(
                "<b>Comparte partida</b> con la original: empieza una nueva y no las mezcles."
                if sw else WARN_3DS)
        self.string_row.setVisible(not sw)          # las cadenas son del otro randomizer
        if sw and self.use_string.isChecked():
            self.use_string.setChecked(False)
        self._refresh_enabled()
        self._refresh_go()

    # --- ② opciones -------------------------------------------------------------------
    def _build_options(self) -> QWidget:
        frame = QWidget()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(theme.PAD, 20, theme.PAD, 0)
        lay.setSpacing(16)

        self.mine_btn = QToolButton()
        self.mine_btn.setProperty("variant", "ghost")
        self.mine_btn.setText("Mis presets")
        self.mine_btn.setIcon(icons.icon("save", theme.MUTED, active=theme.TEXT))
        self.mine_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.mine_btn.setPopupMode(QToolButton.InstantPopup)
        self.mine_btn.setCursor(Qt.PointingHandCursor)
        self.mine_btn.setMenu(QMenu(self.mine_btn))
        self.mine_btn.menu().aboutToShow.connect(self._fill_mine_menu)
        reset_btn = button("Restablecer", "refresh", "ghost",
                           tip="Dejar todas las opciones sin cambios")
        reset_btn.clicked.connect(lambda: self._apply_preset_values(rnd.default_values(), CUSTOM))
        right = QWidget()
        rl = QHBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        rl.addWidget(self.mine_btn)
        rl.addWidget(reset_btn)
        title = SectionTitle(None, "Qué se mezcla", right)
        lay.addWidget(title)

        self.preset_cards: dict[str, PresetCard] = {}
        names = list(rnd.PRESETS) + [CUSTOM]
        for name in names:
            pc = PresetCard(name, PRESET_INFO.get(name, ""), name == names[0], name == names[-1])
            pc.clicked.connect(lambda _=False, n=name: self._on_preset(n))
            self.preset_cards[name] = pc
        lay.addWidget(PresetStrip(list(self.preset_cards.values())))

        self.string_note = Callout("info", "Estás usando una <b>cadena de ajustes</b>: las "
                                           "opciones de aquí no se aplican.")
        self.string_note.setVisible(False)
        lay.addWidget(self.string_note)

        self.edit_note = Callout("info", "")
        self.edit_note.text.linkActivated.connect(lambda _l: self._stop_editing())
        self.edit_note.setVisible(False)
        lay.addWidget(self.edit_note)

        self.options_body = QWidget()
        body = QHBoxLayout(self.options_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(28)
        self.categories = QListWidget(objectName="CategoryList")
        self.categories.setItemDelegate(CategoryDelegate(self.categories))
        self.categories.setFixedWidth(148)
        self.categories.setMouseTracking(True)
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Todas las opciones seguidas; la lista de la izquierda salta a cada apartado y marca
        # por dónde vas
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 16, 40)
        col.setSpacing(0)
        self.sections: list[QWidget] = []
        self.dividers: dict[str, QWidget] = {}
        for group, opts in rnd.OPTION_GROUPS:
            self.categories.addItem(QListWidgetItem(group))
            head = label(group, "h2")
            head.setContentsMargins(0, 26 if self.sections else 4, 0, 6)
            self.sections.append(head)
            col.addWidget(head)
            for i, opt in enumerate(opts):
                w = self._make_widget(opt)
                self.widgets[opt.key] = w
                row = OptionRow(opt, w)
                self.rows[opt.key] = row
                if i:
                    self.dividers[opt.key] = divider()
                    col.addWidget(self.dividers[opt.key])
                col.addWidget(row)
        col.addSpacing(10)
        col.addWidget(label("Solo salen las opciones que admite el juego elegido.", "faint",
                            wrap=True))
        col.addStretch(1)
        self.option_scroll = QScrollArea()
        self.option_scroll.setWidgetResizable(True)
        self.option_scroll.setFrameShape(QFrame.NoFrame)
        self.option_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.option_scroll.setWidget(page)
        self.option_scroll.verticalScrollBar().valueChanged.connect(self._mark_section)
        self.categories.setCurrentRow(0)
        self.categories.itemClicked.connect(
            lambda it: self._go_section(self.categories.row(it)))
        self.categories.itemActivated.connect(
            lambda it: self._go_section(self.categories.row(it)))
        body.addWidget(self.categories)
        body.addWidget(self.option_scroll, 1)
        lay.addWidget(self.options_body, 1)
        return frame

    def _go_section(self, i: int):
        bar = self.option_scroll.verticalScrollBar()
        y = self.sections[i].y() + (22 if i else 0)
        self._jump = i
        self.categories.setCurrentRow(i)
        self._slide = QPropertyAnimation(bar, b"value", self)
        self._slide.setDuration(180)
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._slide.setEndValue(min(y, bar.maximum()))
        self._slide.finished.connect(lambda: setattr(self, "_jump", None))
        self._slide.start()

    def _mark_section(self, y: int):
        if getattr(self, "_jump", None) is not None:       # ha pulsado un apartado: se respeta
            return
        bar = self.option_scroll.verticalScrollBar()
        shown = [i for i, h in enumerate(self.sections) if h.isVisibleTo(h.parentWidget())]
        row = max((i for i in shown if self.sections[i].y() <= y + 60), default=0)
        if bar.maximum() and y >= bar.maximum():
            row = shown[-1]
        self.categories.setCurrentRow(row)

    def _make_widget(self, opt: rnd.Opt) -> QWidget:
        if opt.kind in ("bool", "tweak"):
            w = ToggleSwitch()
            w.toggled.connect(self._changed)
        elif opt.kind == "choice":
            w = Combo()
            for value, text in opt.choices:
                w.addItem(text, value)
            w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(12)
            w.setFixedWidth(244)             # todos igual de anchos y cabe la opción más larga
            w.currentIndexChanged.connect(self._changed)
        elif opt.kind == "species":
            w = SpeciesCombo()
            w.setFixedWidth(244)
            w.currentIndexChanged.connect(self._changed)
        elif opt.kind == "gens":
            w = GensPicker()
            w.changed.connect(self._changed)
        elif opt.suffix.strip() == "%":
            w = PercentSlider(opt.min, opt.max)
            w.valueChanged.connect(self._changed)
        else:
            w = QSpinBox()
            w.setRange(opt.min, opt.max)
            w.setSuffix(opt.suffix)
            w.setMinimumWidth(90)
            w.valueChanged.connect(self._changed)
        w.setToolTip(opt.tip)
        return w

    def values(self) -> dict:
        out = {}
        for key, w in self.widgets.items():
            if isinstance(w, ToggleSwitch):
                out[key] = w.isChecked()
            elif isinstance(w, QComboBox):
                out[key] = w.currentData()
            else:
                out[key] = w.value()
        return out

    def load_values(self, values: dict):
        self._loading = True
        for key, w in self.widgets.items():
            opt = rnd.ALL_OPTS[key]
            v = values.get(key, False if opt.kind == "tweak" else opt.default)
            if isinstance(w, ToggleSwitch):
                w.setChecked(bool(v))
            elif isinstance(w, QComboBox):
                w.setCurrentIndex(max(0, w.findData(v)))
            elif isinstance(w, GensPicker):
                w.set_value(v)
            else:
                w.setValue(int(v))
        self._loading = False
        self._refresh_enabled()

    def _changed(self, *_):
        if self._loading:
            return
        self._set_preset(CUSTOM)
        self._refresh_enabled()

    def _refresh_enabled(self):
        if not self.rows:
            return
        g = self.current_game()
        self._fit_to_game(g)
        values = self.values()
        defaults = rnd.default_values()
        counts = []
        for group, opts in rnd.OPTION_GROUPS:
            n = 0
            for opt in opts:
                active = rnd.is_active(opt, values)
                exists = rnd.exists_in(opt, g)
                valid = opt.kind != "choice" or rnd.choice_ok(opt, values[opt.key], g)
                row = self.rows[opt.key]
                show = exists and (active or not opt.enabled_value)
                row.setVisible(show)
                row.setEnabled(active and exists)
                clash = active and valid and rnd.clashes(opt.key, values, g)
                row.set_note(f"«{self.widgets[opt.key].currentText()}» no existe en este "
                             "juego: se queda como si no la hubieras elegido" if not valid else
                             clash or "")
                if opt.key in self.dividers:
                    self.dividers[opt.key].setVisible(show and any(
                        rnd.exists_in(o, g) for o in opts[:opts.index(opt)]))
                if active and exists and valid and not clash and values[opt.key] != defaults[opt.key]:
                    n += 1
            counts.append(n)
        for i, (_group, opts) in enumerate(rnd.OPTION_GROUPS):
            some = any(rnd.exists_in(o, g) for o in opts)
            self.sections[i].setVisible(some)
            self.categories.item(i).setHidden(not some)
        for i, n in enumerate(counts):
            self.categories.item(i).setData(CategoryDelegate.CountRole, n)
        total = sum(counts)
        self.summary.setText(
            f"<b>{self.preset_name}</b>, {total} opción cambiada" if total == 1 else
            f"<b>{self.preset_name}</b>, {total} opciones cambiadas" if total else
            f"<b>{self.preset_name}</b>, sin cambios todavía")
        self._refresh_go()

    def _fit_to_game(self, g: Game | None):
        """Los desplegables, con los valores que admite el juego elegido."""
        if g is self._fitted:
            return
        self._fitted = g
        for key, w in self.widgets.items():
            opt = rnd.ALL_OPTS[key]
            if opt.kind == "choice":
                for i, (value, _text) in enumerate(opt.choices):
                    w.model().item(i).setEnabled(rnd.choice_ok(opt, value, g))
            elif opt.kind == "gens":
                w.set_last(g.gen if g and g.gen else 7)
            elif opt.kind == "species":
                w.set_last(rnd.max_species(g) or max(rnd.MAX_SPECIES.values()))

    # presets
    def _set_preset(self, name: str):
        self.preset_name = name
        shown = name if name in self.preset_cards else CUSTOM
        for n, pc in self.preset_cards.items():
            pc.setChecked(n == shown)
        mine = self.config.data.get("rando_presets", {})
        self.preset_cards[CUSTOM].set_desc(f"Preset tuyo: {name}" if name in mine
                                           else PRESET_INFO[CUSTOM])

    def _on_preset(self, name: str):
        if name == CUSTOM:
            self._set_preset(CUSTOM)
            return
        self._apply_preset_values(rnd.preset_values(name, self.config), name)

    def _apply_preset_values(self, values: dict, name: str):
        self.load_values(values)
        self._set_preset(name)
        self._refresh_enabled()

    def _fill_mine_menu(self):
        menu = self.mine_btn.menu()
        menu.clear()
        mine = self.config.data.get("rando_presets", {})
        if mine:
            for name in mine:
                menu.addAction(name, lambda n=name: self._apply_preset_values(
                    rnd.preset_values(n, self.config), n))
            menu.addSeparator()
        else:
            menu.addAction("Aún no tienes presets guardados").setEnabled(False)
            menu.addSeparator()
        menu.addAction(icons.icon("save", theme.MUTED), "Guardar opciones actuales…",
                       self._save_preset)
        if mine:
            sub = menu.addMenu(icons.icon("trash", theme.MUTED), "Borrar preset")
            for name in mine:
                sub.addAction(name, lambda n=name: self._delete_preset(n))

    def _save_preset(self):
        name, ok = QInputDialog.getText(self, "Guardar preset", "Nombre del preset:")
        name = name.strip()
        if not ok or not name:
            return
        if name in rnd.PRESETS or name == CUSTOM:
            QMessageBox.warning(self, "Nombre reservado", "Ese nombre ya lo usa un preset de serie.")
            return
        self.config.data.setdefault("rando_presets", {})[name] = self.values()
        self.config.save()
        self._set_preset(name)
        self._refresh_enabled()

    def _delete_preset(self, name: str):
        presets = self.config.data.get("rando_presets", {})
        if name in presets and QMessageBox.question(
                self, "Borrar preset", f"¿Borrar el preset «{name}»?") == QMessageBox.Yes:
            presets.pop(name)
            self.config.save()
            if self.preset_name == name:
                self._set_preset(CUSTOM)
                self._refresh_enabled()

    # --- ③ generar ---------------------------------------------------------------------
    def _build_run(self) -> QWidget:
        """La ficha de la derecha, igual que en Biblioteca: portada, título y el botón."""
        self.run_panel = frame = RunPanel()
        # Con avisos arriba o en pantallas bajas no cabe todo: se desplaza en vez de solaparse
        outer = QVBoxLayout(frame)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.run_scroll = scroll
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(theme.PAD, theme.PAD, theme.PAD, 18)
        lay.setSpacing(0)

        self.sel_cover = QLabel(alignment=Qt.AlignRight | Qt.AlignBottom)
        self.sel_title = label("", "h1", wrap=True)
        self.sel_sub = label("", "muted", wrap=True)
        self.summary = label("", rich=True, wrap=True)
        self.go_btn = button("Randomizar", "sparkle", "primary", "lg")
        self.go_btn.setFixedHeight(54)
        self.go_btn.clicked.connect(self.start)
        lay.addWidget(self.sel_cover)
        lay.addSpacing(16)
        lay.addWidget(self.sel_title)
        lay.addSpacing(4)
        lay.addWidget(self.sel_sub)
        lay.addSpacing(16)
        lay.addWidget(self.go_btn)
        lay.addSpacing(10)
        lay.addWidget(self.summary)

        # Lo que va pasando sale justo debajo del botón
        state = QVBoxLayout()
        state.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.status = label("", "caption", wrap=True)
        self.status.setVisible(False)
        self.result = Callout("ok", "")
        self.result.setVisible(False)
        self.result_row = QWidget()
        rr = QHBoxLayout(self.result_row)
        rr.setContentsMargins(0, 0, 0, 0)
        rr.setSpacing(6)
        self.play_btn = button("Jugar ahora", "play", "primary")
        self.play_btn.clicked.connect(
            lambda: self.last_output and self.play_requested.emit(self.last_output))
        self.copy_btn = icon_button("copy", "Copiar la cadena de ajustes de esta ROM", "icon")
        self.copy_btn.clicked.connect(self._copy_string)
        self.folder_btn = icon_button("folder", "Mostrar la ROM en el Explorador", "icon")
        self.folder_btn.clicked.connect(
            lambda: self.last_output and open_in_explorer(Path(self.last_output), select=True))
        rr.addWidget(self.play_btn, 1)
        rr.addWidget(self.copy_btn)
        rr.addWidget(self.folder_btn)
        self.result_row.setVisible(False)
        self.warn_3ds = Callout("warn", WARN_3DS)
        self.warn_3ds.setVisible(False)
        state.setContentsMargins(0, 12, 0, 0)
        for w in (self.progress, self.status, self.result, self.result_row, self.warn_3ds):
            state.addWidget(w)
        lay.addLayout(state)
        lay.addSpacing(20)

        lay.addWidget(label("Semilla", "h3"))
        lay.addSpacing(6)
        self.seed_row = QWidget()
        row = QHBoxLayout(self.seed_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.seed_edit = QLineEdit(str(rnd.new_seed()), objectName="Mono")
        self.seed_edit.textChanged.connect(self._refresh_go)
        dice = icon_button("dice", "Semilla nueva al azar", "icon")
        dice.clicked.connect(lambda: self.seed_edit.setText(str(rnd.new_seed())))
        self.seed_edit.setFixedHeight(38)
        dice.setFixedHeight(38)
        row.addWidget(self.seed_edit, 1)
        row.addWidget(dice)
        lay.addWidget(self.seed_row)
        lay.addSpacing(6)
        self.seed_note = label("Misma semilla y mismas opciones dan la misma partida.", "caption", wrap=True)
        lay.addWidget(self.seed_note)
        lay.addSpacing(16)

        self.string_row = QWidget()
        srow = QHBoxLayout(self.string_row)
        srow.setContentsMargins(0, 0, 0, 0)
        srow.addWidget(label("Usar una cadena de ajustes"), 1)
        self.use_string = ToggleSwitch()
        self.use_string.setToolTip("Pega una cadena de ajustes del randomizer (por ejemplo, de "
                                   "una partida compartida) en vez de usar las opciones.")
        self.use_string.toggled.connect(self._on_use_string)
        srow.addWidget(self.use_string)
        lay.addWidget(self.string_row)
        self.string_edit = QPlainTextEdit(objectName="Mono")
        self.string_edit.setPlaceholderText("Pega aquí la cadena de ajustes…")
        self.string_edit.setFixedHeight(64)
        self.string_edit.setVisible(False)
        lay.addSpacing(8)
        self.string_edit.textChanged.connect(self._refresh_go)
        lay.addWidget(self.string_edit)

        lay.addSpacing(16)
        lay.addStretch(1)

        self.log = QPlainTextEdit(objectName="Log", readOnly=True)
        self.log.setPlaceholderText("Aquí aparecerá lo que va haciendo el randomizer.")
        self.log.setFixedHeight(150)
        self.log_section = Collapsible("Registro del randomizer", self.log)
        lay.addWidget(self.log_section)
        return frame

    def _on_use_string(self, on: bool):
        self.string_edit.setVisible(on)
        self.options_body.setEnabled(not on)
        self.string_note.setVisible(on)
        for pc in self.preset_cards.values():
            pc.setEnabled(not on)
        if on:
            self.string_edit.setFocus()
        self._refresh_go()

    def _refresh_go(self, *_):
        if not hasattr(self, "go_btn") or self.proc is not None:
            return
        ok = self.current_game() is not None and self.seed_edit.text().strip().lstrip("-").isdigit()
        if self.use_string.isChecked():
            ok = ok and bool(self.string_edit.toPlainText().strip())
        self.go_btn.setEnabled(ok)

    def _copy_string(self):
        QApplication.clipboard().setText(self.last_string)
        self.status.setText("Cadena de ajustes copiada.")
        self.status.setVisible(True)

    def _print(self, text: str):
        self.log.moveCursor(QTextCursor.End)
        self.log.insertPlainText(text)
        self.log.moveCursor(QTextCursor.End)

    def _update_progress(self):
        secs = self.clock.elapsed() // 1000
        g = self.pending["game"] if self.pending else None
        extra = ". En 3DS puede tardar varios minutos" if g and g.platform == "3ds" else ""
        self.status.setText(f"Randomizando… {secs // 60}:{secs % 60:02d}{extra}")

    def start(self):
        g = self.current_game()
        if not g or self.proc is not None:
            return
        sw = rnd.is_swsh(g)
        if sw:
            from .switch_dialogs import ensure_rando_data
            if not ensure_rando_data(self.window(), g, self.config):
                return
        java, jar, msg = (None, None, "") if sw else rnd.find_tools(self.config)
        if not sw and (not java or not jar):
            QMessageBox.warning(self, "Falta el randomizer", msg or "No encuentro el randomizer.")
            return
        seed_text = self.seed_edit.text().strip()
        if not seed_text.lstrip("-").isdigit():
            QMessageBox.warning(self, "Semilla no válida", "La semilla tiene que ser un número.")
            return
        seed = int(seed_text)
        settings_string = self.string_edit.toPlainText().strip() if self.use_string.isChecked() else ""
        if self.use_string.isChecked() and not settings_string:
            QMessageBox.warning(self, "Falta la cadena", "Pega una cadena de ajustes o desactiva la opción.")
            return
        values = None if settings_string else self.values()
        wrong = rnd.problem(values, g) if values else ""
        if wrong:
            QMessageBox.warning(self, "Revisa las opciones", wrong)
            return
        edit, changed = self.editing, None
        if edit:
            before = rando_edit.saved_values(edit[0].rando)
            if values and before:
                changed = rando_edit.option_changes(before, values, g)
            if changed == [] or settings_string and settings_string == edit[0].rando.get("settings_string"):
                QMessageBox.information(self, "Sin cambios", "No has cambiado ninguna opción que afecte a este juego.")
                return
        out = rando_edit.output_path(edit[0]) if edit else rnd.output_path(self.config, g, seed)
        if not edit and out.exists() and QMessageBox.question(
                self, "Ya existe", f"Ya hay una ROM con esa semilla:\n{out.name}\n\n¿Sobrescribirla?"
        ) != QMessageBox.Yes:
            return
        name = "" if edit else ask_name(self, self._suggest_name(g, out))
        if name is None:
            return
        self.log.clear()
        self._print(f"Randomizando {g.title} (semilla {seed})…\n")
        self.pending = {"game": g, "seed": seed, "out": out, "values": values,
                        "preset": self.preset_name if values else "Cadena de ajustes",
                        "string": settings_string, "changes": [], "edit": edit, "changed": changed,
                        "parts": None, "name": name}
        self.go_btn.setEnabled(False)
        self.go_btn.setText("Randomizando…")
        self.result.setVisible(False)
        self.result_row.setVisible(False)
        self.progress.setVisible(True)
        self.status.setVisible(True)
        self.clock.start()
        self._update_progress()
        self.tick.start()
        self._launch()

    def _launch(self):
        p = self.pending
        p["errors"], p["output"] = [], []
        if p["edit"]:
            program, args, workdir = rando_edit.build_command(self.config, p["game"], p["edit"][0], p["out"],
                                                              p["values"], p["string"])
        elif rnd.is_swsh(p["game"]):
            program, args, workdir = rnd.build_swsh_command(p["game"], p["out"], p["seed"], p["values"])
        else:
            program, args, workdir = rnd.build_command(self.config, p["game"], p["out"], p["seed"],
                                                       p["values"], p["string"])
        self.proc = QProcess(self)
        self.proc.setProgram(program)
        self.proc.setArguments(args)
        self.proc.setWorkingDirectory(workdir)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._error)
        self.proc.started.connect(lambda: procs.adopt(self.proc.processId()) if self.proc else None)
        self.proc.start()

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        for line in data.splitlines(True):
            if line.startswith("SETTINGS_STRING="):
                self.pending["string"] = line.split("=", 1)[1].strip()
                continue
            if line.startswith("CHANGES="):
                self.pending["parts"] = rando_edit.parse_changes(line.split("=", 1)[1])
                continue
            if line.strip().isdigit() or line.startswith("Picked up "):   # ruido de Java
                continue
            if line.startswith("Usage: java"):
                self._hide_usage = True        # la ayuda del randomizer no aporta nada aquí
            if getattr(self, "_hide_usage", False):
                continue
            if self.pending is not None:
                self.pending["output"].append(line)
            if line.startswith("ERROR:") and self.pending is not None:
                self.pending.setdefault("errors", []).append(line[6:].strip())
            self._print(line)

    def _error(self, err):
        if err == QProcess.FailedToStart:
            self._print(f"\nNo se pudo arrancar: {self.proc.errorString()}\n")
            self._show_result(False, "No se pudo arrancar el randomizer. Revisa su carpeta en "
                                     "Ajustes.")
            self._done()

    def _finished(self, code, _status):
        p = self.pending
        if code == 0 and p and p["edit"] and p["out"].exists():
            self._finish_edit(p)
        elif code == 0 and p and p["out"].exists():
            logs.log.info("Randomizer: %s creado", p["out"].name)
            rnd.write_sidecar(p["out"], p["game"], p["seed"], p["preset"], p["values"], p["string"])
            self._print(f"\n✔ Listo: {p['out'].name}\n")
            self.last_output = str(p["out"])
            self.last_string = p["string"]
            secs = self.clock.elapsed() // 1000
            self._show_result(True, f"<b>ROM creada</b> en {secs // 60}:{secs % 60:02d}<br>"
                                    f"<span style='color:{theme.MUTED}'>{html.escape(p['name'] or p['out'].name)}</span><br>"
                                    "Ya la tienes en <b>Randomizadas</b>."
                                    + self._changes_text(p["changes"]))
            self.copy_btn.setEnabled(bool(self.last_string))
            self.seed_edit.setText(str(rnd.new_seed()))
            self.randomized.emit(str(p["out"]), p["name"])
        else:
            if p and self._retry(p):
                return
            self._print(f"\n✖ El randomizer terminó con error (código {code}).\n")
            errors = (p or {}).get("errors") or []
            logs.log.error("Randomizer: falló %s (código %s): %s",
                           p["game"].title if p else "?", code, " | ".join(errors) or "sin detalle")
            reason = explain_error(errors[0]) if errors else "Mira el registro para ver el motivo."
            if p and p["edit"]:
                self._remove(p["out"])
                reason += " No se ha cambiado nada: tu ROM y tu partida siguen como estaban."
            self._show_result(False, f"<b>El randomizer ha fallado.</b><br>{html.escape(reason)}")
        self._hide_usage = False
        self._done()

    def _finish_edit(self, p: dict):
        """La editada está creada aparte: se enseña qué cambia y, si acepta, se pone en lugar de la suya."""
        made, base = p["edit"]
        self.tick.stop()
        self.status.setVisible(False)
        self.progress.setVisible(False)
        if p["changes"] and p["values"]:             # se quitó alguna condición para poder crearla
            p["changed"] = rando_edit.option_changes(rando_edit.saved_values(made.rando), p["values"], base)
        done = bool(self.apply_edit) and self.apply_edit(made, base, p["out"], p["changed"], p["parts"], p["preset"],
                                                         p["values"], p["string"])
        self._remove(p["out"])
        if not done:
            self._print("\nNo se ha cambiado nada.\n")
            self._show_result(False, "<b>No se ha cambiado nada.</b> Tu ROM y tu partida siguen como estaban.",
                              kind="info")
            return
        self._print(f"\n✔ Listo: {made.rom_path.name}\n")
        self.last_output, self.last_string = str(made.rom_path), p["string"]
        self._show_result(True, f"<b>Cambios aplicados</b><br><span style='color:{theme.MUTED}'>"
                                f"{html.escape(made.rom_path.name)}</span><br>Sigue con tu partida, sin cargar estados "
                                "guardados del emulador de antes." + self._changes_text(p["changes"]))
        self.copy_btn.setEnabled(bool(self.last_string))
        self.editing = None
        self.seed_edit.setText(str(rnd.new_seed()))

    @staticmethod
    def _remove(out: Path):
        for part in ("", ".log", ".part", rnd.SIDE_SUFFIX):
            try:
                Path(str(out) + part).unlink(missing_ok=True)
            except OSError:
                pass

    def _retry(self, p: dict) -> bool:
        """Si las opciones no dejaban ningún Pokémon, repite con una condición menos."""
        less = rnd.relax(p["values"], p["game"], "".join(p["output"])) if p["values"] else None
        if not less:
            return False
        p["values"], change = less
        p["changes"].append(change)
        p["string"] = ""
        logs.log.warning("Randomizer: %s, se repite. %s", p["game"].title, change)
        self._print(f"\n↻ Con todo lo elegido no quedan Pokémon suficientes. {change} Lo intento otra vez…\n")
        if self.proc:
            self.proc.deleteLater()
        self._launch()
        return True

    @staticmethod
    def _changes_text(changes: list[str]) -> str:
        if not changes:
            return ""
        return ("<br><br><b>Con todo lo que elegiste no quedaban Pokémon suficientes.</b><br>"
                + "<br>".join(html.escape(c) for c in changes))

    def _show_result(self, ok: bool, text: str, kind: str = ""):
        self.result.set_kind(kind or ("ok" if ok else "error"))
        self.result.set_text(text)
        self.result.setVisible(True)
        self.result_row.setVisible(ok)
        last = self.result_row if ok else self.result
        QTimer.singleShot(50, lambda: self.run_scroll.ensureWidgetVisible(last, 0, 20))
        if not ok and not kind:
            self.log_section.set_expanded(True)

    def _done(self):
        self.tick.stop()
        self.progress.setVisible(False)
        self.status.setVisible(False)
        if self.proc:
            self.proc.deleteLater()
        self.proc = None
        self._show_editing()

    def busy(self) -> bool:
        return self.proc is not None

    def cancel(self):
        """Para el randomizer y borra la ROM a medias (al cerrar el launcher)."""
        if not self.proc:
            return
        p = self.pending or {}
        self.proc.finished.disconnect(self._finished)
        self.proc.kill()
        self.proc.waitForFinished(3000)
        out = p.get("out")
        if out:
            self._remove(out)
        self._done()
