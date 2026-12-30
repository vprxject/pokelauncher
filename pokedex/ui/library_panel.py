"""Biblioteca de la ventana principal: barra lateral, rejilla, filtros y panel de detalle."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QScrollArea, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from .. import cia, rando_edit, saves, switch
from ..catalog import PLATFORMS, ROMAN
from ..config import expand
from ..panel import store as panel_store
from ..romscan import Game
from . import covers, icons, panel_session, theme
from .util import open_in_explorer
from .widgets import (CutPanel, GameCardDelegate, GameGrid, GameListModel, LinkButton, SideItem,
                      ToggleSwitch, button, chip, cover_pixmap, display_title, icon_button, label, repolish,
                      short_title, subtitle)


class DetailPanel(CutPanel):
    """Ficha del juego. Se estrecha en ventanas pequeñas y ajusta la portada al alto."""
    cover: QLabel

    def fit(self, window_w: int, window_h: int):
        self.setFixedWidth(400 if window_w >= 1300 else 350)
        self.cover.setFixedHeight(self.cover_side(window_h))

    def cover_side(self, window_h: int | None = None) -> int:
        h = window_h or self.window().height()
        return max(170, min(self.width() - 2 * theme.PAD - 60, 264, h - 540))


class LibraryMixin:
    """Parte de MainWindow (se mezcla en ella: usa sus atributos)."""

    # --- construcción -----------------------------------------------------
    def _build_gen_strip(self) -> QWidget:
        """Tira de generaciones, encima de la búsqueda."""
        strip = QWidget()
        lay = QHBoxLayout(strip)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.gen_group = QButtonGroup(self)
        self.gen_group.setExclusive(True)
        self.gen_buttons: dict[int | str, SideItem] = {}
        for key, text, tip in [("all", "Todas", "Todas las generaciones")] \
                + [(g, ROMAN[g], f"Generación {ROMAN[g]}") for g in range(1, 10)] \
                + [("other", "Otras", "ROMs que no son de la saga principal")]:
            btn = SideItem(text, tip)
            btn.clicked.connect(lambda _=False, k=key: self.set_gen_filter(k))
            self.gen_group.addButton(btn)
            self.gen_buttons[key] = btn
            lay.addWidget(btn)
        self.gen_buttons["all"].setChecked(True)
        lay.addStretch(1)
        return strip

    def _build_screen(self) -> QWidget:
        screen = QWidget()
        lay = QVBoxLayout(screen)
        edge = GameCardDelegate.LEFT                # aire de las portadas para su marco
        lay.setContentsMargins(theme.PAD - edge, 20, 0, 0)
        lay.setSpacing(0)

        strip = QHBoxLayout()
        strip.setContentsMargins(0, 0, 0, 0)
        strip.addWidget(self._build_gen_strip())
        lay.addLayout(strip)
        lay.addSpacing(14)

        bar = QHBoxLayout()
        bar.setContentsMargins(edge, 0, theme.PAD, 0)
        bar.setSpacing(8)
        self.search = QLineEdit(placeholderText="Buscar juego")
        self.search.addAction(icons.icon("search", theme.MUTED), QLineEdit.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Ctrl+F")
        self.search.textChanged.connect(self.apply_filter)
        self.platform_box = QComboBox()
        self.platform_box.addItem("Todas las consolas", "all")
        for key, info in PLATFORMS.items():
            self.platform_box.addItem(info["name"], key)
        self.platform_box.setMinimumWidth(190)
        self.platform_box.currentIndexChanged.connect(self.apply_filter)
        reload_btn = icon_button("refresh", "Volver a buscar juegos en la carpeta (F5)", "icon")
        reload_btn.clicked.connect(self.reload_games)
        for w in (self.search, self.platform_box, reload_btn):
            w.setFixedHeight(38)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.platform_box)
        bar.addWidget(reload_btn)
        lay.addLayout(bar)
        lay.addSpacing(16)

        self.stack = QStackedWidget()
        shelf = QHBoxLayout()
        shelf.setContentsMargins(0, 0, 6, 0)
        shelf.addWidget(self.stack)
        lay.addLayout(shelf, 1)

        self.model = GameListModel(self)
        self.grid = GameGrid()
        self.grid.setModel(self.model)
        self.grid.setItemDelegate(GameCardDelegate(self.grid, self.running))
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        self.grid.selectionModel().currentChanged.connect(self._on_current)
        self.grid.doubleClicked.connect(lambda _: self.play_current())
        self.stack.addWidget(self.grid)

        # Vacío: qué pasa y qué hacer, alineado con lo demás en vez de flotar en el centro
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(edge, 40, 40, 0)
        el.setSpacing(10)
        self.empty_title = label("", "h1", wrap=True)
        self.empty_text = label("", "muted", wrap=True)
        self.empty_btn = button("Elegir carpeta de ROMs", "folder", "primary", "lg")
        self.empty_btn.clicked.connect(self.choose_roms_dir)
        el.addWidget(self.empty_title)
        el.addWidget(self.empty_text)
        el.addSpacing(10)
        el.addWidget(self.empty_btn, 0, Qt.AlignLeft)
        el.addStretch(1)
        self.stack.addWidget(self.empty)
        return screen

    def _build_detail(self) -> QWidget:
        panel = DetailPanel()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(theme.PAD, theme.PAD, theme.PAD, 18)
        lay.setSpacing(0)

        self.d_cover = QLabel(alignment=Qt.AlignRight | Qt.AlignBottom)
        panel.cover = self.d_cover
        self.d_title = label("", "display", wrap=True)
        self.d_sub = label("", "muted", wrap=True)
        self.d_chips = QHBoxLayout()
        self.d_chips.setSpacing(6)
        self.d_chips.addStretch(1)
        self.d_info = label("", wrap=True, rich=True)
        self.d_info.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.d_info.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.d_info.linkActivated.connect(
            lambda link: {"opciones": self.show_rando_options, "nombre": self.rename_random}.get(
                link, self.choose_save_dir)())

        self.play_btn = button("Jugar", "play", "primary", "lg")
        self.play_btn.setFixedHeight(54)
        self.play_btn.clicked.connect(self.play_or_close)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.backup_btn = button("Copia ahora", tip="Guardar ahora una copia de la partida")
        self.backup_btn.clicked.connect(self.backup_current)
        self.restore_btn = button("Ver copias", tip="Ver y restaurar copias de la partida")
        self.restore_btn.clicked.connect(self.open_backups)
        self.more_btn = QToolButton()
        self.more_btn.setIcon(icons.icon("more", theme.TEXT))
        self.more_btn.setIconSize(QSize(18, 18))
        self.more_btn.setToolTip("Más opciones")
        self.more_btn.setAccessibleName("Más opciones")
        self.more_btn.setPopupMode(QToolButton.InstantPopup)
        self.more_btn.setMenu(QMenu(self.more_btn))
        self.more_btn.menu().aboutToShow.connect(lambda: self._fill_menu(self.more_btn.menu()))
        self.more_btn.setCursor(Qt.PointingHandCursor)
        for w in (self.backup_btn, self.restore_btn, self.more_btn):
            w.setFixedHeight(36)
        row.addWidget(self.backup_btn, 1)
        row.addWidget(self.restore_btn, 1)
        row.addWidget(self.more_btn)
        self.pkhex_btn = LinkButton("Editar partida con PKHeX",
                                    "Abre PKHeX con la partida de este juego (se hace una copia "
                                    "antes)")
        self.pkhex_btn.clicked.connect(lambda: self.open_pkhex(self.current))

        lay.addWidget(self.d_cover)
        lay.addSpacing(18)
        lay.addWidget(self.d_title)
        lay.addSpacing(4)
        lay.addWidget(self.d_sub)
        self.d_chip_box = QWidget()
        chips = QVBoxLayout(self.d_chip_box)
        chips.setContentsMargins(0, 10, 0, 0)
        chips.addLayout(self.d_chips)
        lay.addWidget(self.d_chip_box)
        lay.addSpacing(16)
        lay.addWidget(self.play_btn)
        lay.addSpacing(10)
        lay.addLayout(row)
        lay.addSpacing(16)
        info_scroll = QScrollArea()
        info_scroll.setWidgetResizable(True)
        info_scroll.setFrameShape(QFrame.NoFrame)
        info_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        info_scroll.setWidget(self.d_info)
        lay.addWidget(info_scroll, 1)
        lay.addSpacing(6)
        lay.addWidget(self.pkhex_btn, 0, Qt.AlignLeft)
        self.panel_row = QWidget()
        pr = QHBoxLayout(self.panel_row)
        pr.setContentsMargins(0, 8, 0, 0)
        pr.setSpacing(12)
        self.panel_switch = ToggleSwitch()
        self.panel_switch.setAccessibleName("Panel de locke")
        self.panel_switch.setToolTip("Al jugar, un panel con tus vidas, medallas y equipo se pone "
                                     "junto al juego")
        self.panel_switch.clicked.connect(self.toggle_panel)
        self.panel_btn = LinkButton("Panel de locke", "Elige el tipo de locke, las vidas y los "
                                                      "gimnasios")
        self.panel_btn.clicked.connect(lambda: self.setup_panel(self.current))
        pr.addWidget(self.panel_switch)
        pr.addWidget(self.panel_btn, 0, Qt.AlignLeft)
        pr.addStretch(1)
        lay.addWidget(self.panel_row)
        self.detail_widgets = [self.play_btn, self.backup_btn, self.restore_btn, self.more_btn,
                               self.pkhex_btn]
        self.detail = panel
        return panel

    def _mode_games(self) -> list[Game]:
        want = self.mode == "random"
        return [g for g in self.games if g.randomized == want]

    def _update_counts(self):
        games = self._mode_games()
        for key, btn in self.gen_buttons.items():
            if key == "all":
                n = len(games)
            elif key == "other":
                n = sum(1 for g in games if not g.gen)
            else:
                n = sum(1 for g in games if g.gen == key)
            btn.set_count(n)
        self.gen_buttons["other"].setVisible(any(not g.gen for g in games))

    def _select_path(self, path: str) -> Game | None:
        target = next((g for g in self.games if str(g.rom_path) == path), None)
        if not target:
            return None
        self.tabbar.setCurrentIndex(1 if target.randomized else 0)
        self.gen_buttons["all"].click()
        self.search.clear()
        self.platform_box.setCurrentIndex(0)
        for row, g in enumerate(self.model.games):
            if g.id == target.id:
                self.grid.setCurrentIndex(self.model.index(row))
                break
        return target

    def set_gen_filter(self, key):
        self.gen_filter = key
        self.apply_filter()

    def apply_filter(self):
        text = self.search.text().strip().lower()
        platform = self.platform_box.currentData()
        shown = []
        for g in self._mode_games():
            if self.gen_filter == "other" and g.gen:
                continue
            if isinstance(self.gen_filter, int) and g.gen != self.gen_filter:
                continue
            if platform != "all" and g.platform != platform:
                continue
            if text and text not in f"{g.title} {g.name}".lower() and text not in g.rom_path.name.lower():
                continue
            shown.append(g)

        keep = self.current.id if self.current else None
        self.model.set_games(shown)
        if not self.config["roms_dir"] and not self.games:
            self._show_empty("Bienvenido a PokeLauncher\nElige la carpeta donde tienes tus ROMs "
                             "para empezar.", True)
        elif self.mode == "random" and not self._mode_games():
            self._show_empty("Aún no hay ROMs randomizadas\n"
                             "Crea la primera desde la pestaña Randomizar.", False)
        elif not self._mode_games():
            self._show_empty("No hay ROMs en la carpeta\n"
                             "Copia tus juegos ahí y pulsa F5. Formatos: .gb .gbc .gba .nds .3ds .cci "
                             ".cxi .cia .nsp .xci", True)
        elif not shown:
            self._show_empty("Ningún juego coincide\nPrueba con otro nombre, otra consola u otra generación.", False)
        else:
            self.stack.setCurrentWidget(self.grid)
            row = next((i for i, g in enumerate(shown) if g.id == keep), 0)
            self.grid.setCurrentIndex(self.model.index(row))
            return
        self.show_game(None)

    def _show_empty(self, text: str, show_button: bool):
        title, _, body = text.partition("\n")
        self.empty_title.setText(title)
        self.empty_text.setText(body)
        self.empty_text.setVisible(bool(body))
        self.empty_btn.setVisible(show_button)
        self.stack.setCurrentWidget(self.empty)

    def _on_current(self, index, _prev=None):
        self.show_game(index.data(GameListModel.GameRole) if index.isValid() else None)

    # --- panel de detalle -------------------------------------------------
    def show_game(self, game: Game | None):
        self.current = game
        for w in self.detail_widgets:
            w.setEnabled(game is not None)
        while self.d_chips.count() > 1:                       # deja el stretch final
            item = self.d_chips.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.play_btn.set_live(False)
        for w in (self.play_btn, self.backup_btn, self.restore_btn, self.more_btn, self.pkhex_btn):
            w.setVisible(game is not None)
        self.d_chip_box.setVisible(False)
        has_panel = panel_session.available(game)
        self.panel_row.setVisible(has_panel)
        if has_panel:
            self.panel_switch.setChecked(panel_store.settings(self.config, game.id)["on"])
        if not game:
            self.d_cover.setPixmap(QPixmap())
            self.d_title.setText("")
            self.d_sub.setText("Elige un juego para ver su partida y sus copias."
                               if self.model.games else "")
            self.d_info.setText("")
            self.play_btn.setText("Jugar")
            self.play_btn.set_icon("play")
            return
        side = self.detail.cover_side()
        self.d_cover.setPixmap(cover_pixmap(game, side, side))
        self.d_title.setText(display_title(game))
        role = "display" if len(display_title(game)) <= 16 else "h1"
        if self.d_title.property("role") != role:
            self.d_title.setProperty("role", role)
            repolish(self.d_title)
        self.d_sub.setText(f"{short_title(game)}. {subtitle(game)}" if game.name else subtitle(game))
        chips = [("Sin instalar", "warn")] if game.is_cia else []
        for i, (text, kind) in enumerate(chips):
            self.d_chips.insertWidget(i, chip(text, kind))
        self.d_chip_box.setVisible(bool(chips))

        emu = self.config.emulator(game.emulator_key)
        emu_path = expand(emu.get("path", ""))
        emu_ok = bool(emu.get("path")) and emu_path.exists()
        found = saves.existing_save_paths(game, self.config)
        expected = saves.save_paths(game, self.config)
        backups = saves.list_backups(game, self.config)
        gcfg = self.config.game(game.id)

        def bad(text):                       # lo que hay que arreglar: rosa y con un «!»
            return f"<span style='color:{theme.DANGER}'><b>!</b> {text}</span>"

        def row(lab, value):
            return (f"<tr><td style='color:{theme.MUTED}; padding:4px 18px 4px 0; "
                    f"white-space:nowrap'>{lab}</td><td style='padding:4px 0'>{value}</td></tr>")

        if found:
            save_txt = "Encontrada en Ryujinx" if game.platform == "switch" and not gcfg.get("save_dir") \
                else ", ".join(p.name for p in found)
        elif expected or (game.platform == "switch" and switch.ryujinx_exe(self.config)
                          and not saves.switch_saves(game, self.config)):
            save_txt = "Se crea al guardar en el juego"
        else:
            many = game.platform == "switch" and saves.switch_saves(game, self.config)
            save_txt = bad(f"{'Hay varias' if many else 'Sin carpeta'}. <a href='carpeta' "
                           f"style='color:{theme.DANGER}'>Elegir carpeta</a>")
        if gcfg.get("save_dir"):
            save_txt += f" <span style='color:{theme.FAINT}'>(carpeta propia)</span>"
        last = backups[0].label if backups else "ninguna"
        played = gcfg.get("last_played")
        played_txt = datetime.fromisoformat(played).strftime("%d/%m/%Y %H:%M") if played else "Nunca"

        rows = ""
        if game.randomized:
            r = game.rando
            rows += (row("Nombre", f"<a href='nombre' style='color:{theme.TEXT}'>"
                                    f"{'Cambiar' if game.name else 'Ponerle uno'}</a>")
                     + row("Semilla", r.get("seed", "?"))
                     + row("Preset", r.get("preset", "?"))
                     + row("Opciones", f"<a href='opciones' style='color:{theme.TEXT}'>Ver o editar</a>")
                     + row("Creada", datetime.fromisoformat(r["created"]).strftime("%d/%m/%Y %H:%M")
                           if r.get("created") else "?")
                     + (row("Editada", rando_edit.edited_text(r)) if rando_edit.edited_text(r) else ""))
        if game.is_cia:
            c = game.cia
            extras = [x for x in cia.related(c, cia.find_cias(self.config["roms_dir"]))
                      if not cia.installed(self.config["azahar_user_dir"], x.title_id)]
            state = ("Cifrado: se descifra al instalar" if c.encrypted
                     else "Listo para instalar")
            if c.encrypted and not cia.decryptor_dir(self.config):
                state = bad("Cifrado: hará falta el desencriptador")
            rows += row(".cia", state)
            if extras:
                rows += row("Con él", ", ".join(
                    f"actualización {x.version_text}" if x.kind == "update" else "DLC"
                    for x in extras))
        rows += (
            row("Archivo", "Instalado en Azahar" if game.detected_by == "instalado en Azahar"
                else game.rom_path.name)
            + row("Partida", save_txt)
            + row("Copias", f"{len(backups)}, la última el {last}" if backups else "Ninguna")
            + row("Jugado", played_txt)
            + row("Emulador", emu_path.stem if emu_ok else bad("Sin configurar. Ponlo en Ajustes"))
        )
        self.d_info.setText(f"<table cellspacing='0' cellpadding='0'>{rows}</table>")
        in_game = game.id in self.running
        closing = game.id in self.closing
        self.play_btn.setEnabled(not closing)
        self.play_btn.set_live(in_game)
        self.play_btn.setText("Cerrando…" if closing else "Cerrar juego" if in_game else
                              "Instalar en Azahar" if game.is_cia else "Jugar")
        self.play_btn.set_icon("stop" if in_game else "download" if game.is_cia else "play")

    def _grid_menu(self, pos):
        if self.grid.indexAt(pos).isValid():
            menu = QMenu(self)
            self._fill_menu(menu, with_play=True)
            menu.exec(self.grid.viewport().mapToGlobal(pos))

    def _fill_menu(self, menu: QMenu, with_play: bool = False):
        menu.clear()
        g = self.current
        if not g:
            return
        if with_play:
            if g.id in self.running:
                menu.addAction("Cerrar juego…", lambda: self.close_game(g)).setEnabled(
                    g.id not in self.closing)
            else:
                menu.addAction("Instalar en Azahar" if g.is_cia else "Jugar", self.play_current)
            menu.addAction("Hacer copia ahora", self.backup_current)
            menu.addAction("Ver copias…", self.open_backups)
            menu.addSeparator()
        menu.addAction("Cambiar portada…", self.change_cover)
        a = menu.addAction("Quitar portada personalizada", self.remove_cover)
        a.setEnabled(covers.custom_cover_path(g) is not None)
        menu.addAction("Editar partida con PKHeX…", lambda: self.open_pkhex(g))
        menu.addSeparator()
        menu.addAction("Elegir carpeta de partida…", self.choose_save_dir)
        a = menu.addAction("Usar ubicación automática", self.reset_save_dir)
        a.setEnabled(bool(self.config.game(g.id).get("save_dir")))
        found = saves.existing_save_paths(g, self.config)
        a = menu.addAction("Abrir carpeta de la partida",
                           lambda: open_in_explorer(found[0], select=True))
        a.setEnabled(bool(found))
        menu.addAction("Mostrar ROM en el Explorador",
                       lambda: open_in_explorer(g.rom_path, select=True))
        if g.randomized:
            menu.addSeparator()
            menu.addAction("Cambiar nombre…", self.rename_random)
            menu.addAction("Ver o editar sus opciones…", self.show_rando_options)
            if rando_edit.has_previous(g.rom_path):
                menu.addAction("Volver a la ROM de antes de editar…", self.undo_rando_edit)
            log = Path(str(g.rom_path) + ".log")
            a = menu.addAction("Ver registro de la randomización",
                               lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(log))))
            a.setEnabled(log.exists())
            a = menu.addAction("Copiar cadena de ajustes",
                               lambda: QApplication.clipboard().setText(g.rando.get("settings_string", "")))
            a.setEnabled(bool(g.rando.get("settings_string")))
            menu.addAction("Borrar esta ROM randomizada…", self.delete_random)
