"""Diálogos: ajustes y gestor de copias de seguridad."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QStandardPaths, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QScrollArea,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .. import graphics, logs, saves, shortcut, switch_graphics
from ..config import EMULATORS, Config
from ..romscan import Game
from . import icons, theme
from .util import open_in_explorer
from .widgets import (CategoryDelegate, ToggleSwitch, button, card, cover_pixmap, divider,
                      icon_button, label)


class PathField(QWidget):
    def __init__(self, value: str, folder: bool, placeholder: str = "", file_filter: str = ""):
        super().__init__()
        self.folder = folder
        self.file_filter = file_filter
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit(value)
        self.edit.setPlaceholderText(placeholder)
        btn = icon_button("folder", "Elegir carpeta" if folder else "Elegir archivo", "icon")
        btn.clicked.connect(self.browse)
        lay.addWidget(self.edit, 1)
        lay.addWidget(btn)

    def browse(self):
        start = self.edit.text() or str(Path.home())
        if self.folder:
            path = QFileDialog.getExistingDirectory(self, "Elegir carpeta", start)
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Elegir ejecutable", start, self.file_filter)
        if path:
            self.edit.setText(str(Path(path)))

    def text(self) -> str:
        return self.edit.text().strip()


RADMIN_EXIT = [
    ("si_lo_abri", "Cerrarlo si lo abrió PokeLauncher"),
    ("siempre", "Cerrarlo siempre"),
    ("dejar", "Dejarlo abierto"),
]


class SettingsPage(QScrollArea):
    """Página de ajustes: título, descripción y filas «nombre + explicación | control»."""

    def __init__(self, title: str, desc: str):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.setWidget(body)
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(32, 26, 32, 20)
        self.lay.setSpacing(0)
        self.lay.addWidget(label(title, "h1"))
        self.lay.addSpacing(4)
        self.lay.addWidget(label(desc, "muted", wrap=True))
        self.lay.addSpacing(18)
        self._first = True

    def section(self, title: str):
        self.lay.addSpacing(20 if not self._first else 0)
        self.lay.addWidget(label(title, "h2"))
        self.lay.addSpacing(4)
        self._first = True

    def row(self, title: str, desc: str, widget: QWidget, wide: bool = True):
        if not self._first:
            self.lay.addWidget(divider())
        self._first = False
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 12, 0, 12)
        h.setSpacing(24)
        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(2)
        txt.addWidget(label(title, "h3"))
        if desc:
            txt.addWidget(label(desc, "caption", wrap=True))
        left = QWidget()
        left.setLayout(txt)
        left.setFixedWidth(250)
        h.addWidget(left, 0, Qt.AlignTop)
        if wide:
            h.addWidget(widget, 1, Qt.AlignVCenter)
        else:
            h.addStretch(1)
            h.addWidget(widget, 0, Qt.AlignVCenter | Qt.AlignRight)
        self.lay.addWidget(w)

    def finish(self):
        self.lay.addStretch(1)


def _desktop() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.DesktopLocation))


def shortcut_note() -> str:
    """Aviso si ya hay un acceso directo con ese nombre: puede abrir otra versión."""
    return ("\n\nYa tienes uno llamado PokeLauncher: pasará a abrir esta versión."
            if (_desktop() / shortcut.NAME).exists() else "")


def make_shortcut(parent):
    try:
        shortcut.create(_desktop())
    except OSError as e:
        logs.log.warning("Acceso directo: %s", e)
        QMessageBox.warning(parent, "Acceso directo", "No se ha podido crear el acceso directo: Windows o el "
                            "antivirus no han dejado escribir en el Escritorio.\n\nPuedes seguir abriendo "
                            "PokeLauncher con «Abrir PokeLauncher», en su carpeta.")
        return
    QMessageBox.information(parent, "Acceso directo", "Hecho. Ya tienes PokeLauncher en el Escritorio.\n\n"
                            "Si mueves la carpeta de PokeLauncher, habrá que crearlo otra vez.")


class SettingsDialog(QDialog):
    def __init__(self, config: Config, parent=None, games=(), tool_dirs=(), page: str = ""):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Ajustes")
        theme.dark_title_bar(self)
        self.resize(940, 640)
        self.setMinimumSize(860, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        root.addLayout(body, 1)

        nav_panel = card("sink")
        nav_panel.setFixedWidth(224)
        nl = QVBoxLayout(nav_panel)
        nl.setContentsMargins(0, 26, 0, 20)
        nl.setSpacing(18)
        head = label("Ajustes", "h1")
        head.setContentsMargins(theme.PAD, 0, 0, 0)
        nl.addWidget(head)
        self.nav = QListWidget(objectName="CategoryList")
        self.nav.setItemDelegate(CategoryDelegate(self.nav, theme.PAD))
        self.nav.setMouseTracking(True)
        nl.addWidget(self.nav, 1)
        # La firma de la marca: aquí y en ningún otro sitio
        sign = QHBoxLayout()
        sign.setContentsMargins(theme.PAD, 0, 12, 0)
        sign.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(28))
        sign.addWidget(logo)
        sign.addWidget(label("Un proyecto\nde V Project", "caption"), 1)
        nl.addLayout(sign)
        self.pages = QStackedWidget()
        body.addWidget(nav_panel)
        body.addWidget(self.pages, 1)

        # --- General ---
        gen = SettingsPage("General", "Dónde están tus juegos y cómo se guardan las copias de "
                                      "tus partidas.")
        self.roms = PathField(config["roms_dir"], True, "Carpeta donde guardas tus ROMs")
        gen.section("Biblioteca")
        gen.row("Carpeta de ROMs", "Se buscan juegos también en sus subcarpetas.", self.roms)
        gen.section("Copias de seguridad")
        self.auto = ToggleSwitch()
        self.auto.setChecked(bool(config["auto_backup"]))
        gen.row("Copia automática", "Antes y después de cada partida, si la partida ha cambiado.",
                self.auto, wide=False)
        self.backups = PathField(config["backups_dir"], True)
        gen.row("Carpeta de copias", "", self.backups)
        self.maxb = QSpinBox()
        self.maxb.setRange(1, 500)
        self.maxb.setValue(int(config["max_backups"]))
        self.maxb.setFixedWidth(110)
        gen.row("Copias por juego", "Las más antiguas se borran solas.", self.maxb, wide=False)
        gen.section("Discord")
        self.discord = ToggleSwitch()
        self.discord.setChecked(bool(config.data.get("discord", True)))
        gen.row("Mostrar a qué juegas", "Sale «Jugando a Pokémon X con PokeLauncher» si en Discord "
                                        "compartes tu actividad.", self.discord, wide=False)
        gen.section("Ayuda")
        guide_btn = button("Ver la guía")
        guide_btn.clicked.connect(self._guide)
        gen.row("Guía rápida", "Cómo empezar y para qué sirve cada pestaña.", guide_btn, wide=False)
        if shortcut.available():
            link_btn = button("Crear")
            link_btn.clicked.connect(self._shortcut)
            gen.row("Acceso directo", "Abre PokeLauncher desde el Escritorio, con su logo.", link_btn,
                    wide=False)
        gen.finish()

        # --- Emuladores ---
        emus = SettingsPage("Emuladores", "Qué programa abre cada consola. La versión portable ya "
                                          "los trae configurados.")
        self.emu_fields: dict[str, tuple[PathField, QLineEdit]] = {}
        exe_filter = "Ejecutables (*.exe);;Todos los archivos (*)"
        emus.section("Consolas")
        for key, info in EMULATORS.items():
            emu = config.emulator(key)
            path = PathField(emu.get("path", ""), False, info["suggestion"], exe_filter)
            args = QLineEdit(emu.get("args", "{rom}"), objectName="Mono")
            args.setToolTip("Argumentos. {rom} se sustituye por la ruta del juego.\n"
                            "Ejemplos: -f {rom} en mGBA, --fullscreen {rom} en Ryujinx")
            args.setFixedWidth(120)
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(8)
            rl.addWidget(path, 1)
            rl.addWidget(args)
            emus.row(info["label"], f"Recomendado: {info['suggestion'].split(' (')[0]}", row)
            self.emu_fields[key] = (path, args)
        self.pkhex = PathField(config.data.get("pkhex_path", ""), False,
                               "La versión portable ya trae PKHeX",
                               "PKHeX (PKHeX.exe);;Ejecutables (*.exe)")
        emus.row("PKHeX", "Editor de partidas. Vacío = el que trae PokeLauncher.", self.pkhex)
        self.cia_tool = PathField(config.data.get("cia_decryptor", ""), True,
                                  "herramientas\\CIA Decryptor (se pide al instalar un .cia cifrado)")
        switch_btn = button("Preparar Switch…", "key")
        switch_btn.clicked.connect(self._switch_setup)
        emus.row("Switch: claves y firmware", "Ryujinx necesita las de tu consola. No vienen con "
                                              "PokeLauncher: las busca en tu PC.", switch_btn,
                 wide=False)
        emus.row("Desencriptador de .cia", "Opcional. No viene con PokeLauncher: "
                                           "solo se usa con los .cia cifrados.", self.cia_tool)
        emus.section("Rutas de Azahar y del randomizer")
        self.azahar = PathField(config["azahar_user_dir"], True)
        emus.row("Usuario de Azahar", "Donde Azahar guarda partidas y juegos instalados "
                                      "(carpeta con sdmc dentro).", self.azahar)
        self.rando_dir = PathField(config.data.get("randomizer_dir", ""), True,
                                   "Carpeta del Universal Pokémon Randomizer FVX")
        emus.row("Randomizer", "Carpeta del Universal Pokémon Randomizer FVX.", self.rando_dir)
        self.random_dir = PathField(config.data.get("random_dir", ""), True)
        emus.row("ROMs randomizadas", "Dónde se guardan las ROMs que crea el randomizer.",
                 self.random_dir)
        emus.finish()

        # --- Gráficos ---
        gfx = SettingsPage("Gráficos", "Se aplican en cada emulador justo antes de abrir el juego "
                                       "desde PokeLauncher.")
        g = graphics.settings(config)
        self.gba_shader = QComboBox()
        self.gba_shader.addItem("Sin shader (píxeles nítidos)", "")
        shaders = graphics.list_mgba_shaders(config)
        for sid, name, desc in shaders:
            self.gba_shader.addItem(name, sid)
            self.gba_shader.setItemData(self.gba_shader.count() - 1, desc, Qt.ToolTipRole)
        if g["gba_shader"] and self.gba_shader.findData(g["gba_shader"]) < 0:
            self.gba_shader.addItem(g["gba_shader"], g["gba_shader"])
        self.gba_shader.setCurrentIndex(max(0, self.gba_shader.findData(g["gba_shader"])))

        def scale_box(value):
            box = QComboBox()
            for n in range(1, 7):
                box.addItem("Nativa" if n == 1 else f"{n}×", n)
            box.setCurrentIndex(max(0, box.findData(int(value))))
            box.setFixedWidth(170)
            return box

        self.ds_scale = scale_box(g["ds_scale"])
        self.n3ds_scale = scale_box(g["3ds_scale"])
        self.n3ds_filter = QComboBox()
        for i, name in enumerate(graphics.TEXTURE_FILTERS):
            self.n3ds_filter.addItem(name, i)
        self.n3ds_filter.setCurrentIndex(int(g["3ds_texture_filter"]))
        self.n3ds_filter.setFixedWidth(170)
        self.gba_shader.setFixedWidth(260)
        gfx.section("Game Boy Advance, con mGBA")
        gfx.row("Shader", "Imita la pantalla original." if shaders else
                "Configura antes la ruta de mGBA para ver sus shaders.", self.gba_shader, wide=False)
        gfx.section("Nintendo DS, con melonDS")
        gfx.row("Resolución", "Por encima de nativa usa OpenGL.", self.ds_scale, wide=False)
        gfx.section("Nintendo 3DS, con Azahar")
        gfx.row("Resolución", "", self.n3ds_scale, wide=False)
        gfx.row("Filtro de texturas", "Suaviza las texturas al subir la resolución.",
                self.n3ds_filter, wide=False)
        self.switch_level = QComboBox()
        for key, (text, _values) in switch_graphics.LEVELS.items():
            self.switch_level.addItem(text, key)
        self.switch_level.setCurrentIndex(max(0, self.switch_level.findData(g["switch_level"])))
        self.switch_level.setFixedWidth(260)
        gfx.section("Pokémon Espada y Escudo, con Ryujinx")
        gfx.row("Calidad de imagen", "Más resolución, bordes suaves y texturas más nítidas. Pide más a tu "
                                     "tarjeta gráfica: si va a tirones, baja un nivel. No afecta a otros "
                                     "juegos.", self.switch_level, wide=False)
        gfx.finish()

        # --- Online ---
        net = SettingsPage("Online", "Combate online de 3DS y Switch.")
        self.radmin_exit = QComboBox()
        for value, text in RADMIN_EXIT:
            self.radmin_exit.addItem(text, value)
        self.radmin_exit.setCurrentIndex(max(0, self.radmin_exit.findData(
            config.data.get("radmin_al_salir", "si_lo_abri"))))
        self.radmin_exit.setFixedWidth(280)
        net.row("Radmin VPN al cerrar", "Solo cierra la ventana de Radmin; el servicio de VPN de "
                                        "Windows sigue activo.", self.radmin_exit, wide=False)
        from .. import netsetup
        net.section("Tu nombre")
        self.nick = QLineEdit(config.data.get("online_nick") or netsetup.default_name())
        self.nick.setMaxLength(10)
        self.nick.setFixedWidth(220)
        net.row("Nombre en la sala", "4-10 letras sin tildes, números, punto o guion. Se le pone "
                                     "solo a Azahar; cada jugador tiene que tener uno distinto.",
                self.nick, wide=False)
        net.section("Tu red de Radmin")
        self.radmin_net = QLineEdit(config.data.get("radmin_net", ""))
        self.radmin_net.setPlaceholderText("Nombre de la red")
        self.radmin_net_pass = QLineEdit(config.data.get("radmin_net_pass", ""))
        self.radmin_net_pass.setPlaceholderText("Contraseña de la red")
        net.row("Nombre de la red", "Opcional. Va en tus invitaciones para que tus amigos sepan a "
                                    "qué red unirse.", self.radmin_net)
        net.row("Contraseña de la red", "", self.radmin_net_pass)
        net.finish()

        # --- Actualizaciones ---
        from .. import __version__, updates
        upd = SettingsPage("Actualizaciones", f"Tienes la v{__version__}. Las versiones nuevas se "
                                              "descargan de las Releases de GitHub.")
        self.update_check = ToggleSwitch()
        self.update_check.setChecked(config.data.get("update_check", True))
        upd.row("Buscar al abrir", "Avisa arriba cuando haya una versión nueva.",
                self.update_check, wide=False)
        self.update_repo = QLineEdit(config.data.get("update_repo") or updates.DEFAULT_REPO)
        upd.row("Repositorio", "usuario/repositorio de GitHub.", self.update_repo)
        check_row = QHBoxLayout()
        check_row.setContentsMargins(0, 0, 0, 0)
        check_row.setSpacing(12)
        self.update_btn = button("Buscar ahora", "refresh")
        self.update_btn.clicked.connect(self._check_updates)
        self.update_state = label("", "muted", wrap=True)
        check_row.addWidget(self.update_btn)
        check_row.addWidget(self.update_state, 1)
        holder = QWidget()
        holder.setLayout(check_row)
        upd.row("Comprobar", "", holder)
        upd.finish()

        # --- Diagnóstico ---
        from .diagnostics_page import DiagnosticsPage
        self.diag = DiagnosticsPage(config, games, tool_dirs)

        for widget, text in ((gen, "General"), (emus, "Emuladores"), (gfx, "Gráficos"),
                             (net, "Online"), (upd, "Actualizaciones"),
                             (self.diag, "Diagnóstico")):
            self.pages.addWidget(widget)
            self.nav.addItem(QListWidgetItem(text))
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow({"diagnostico": 5, "actualizaciones": 4}.get(page, 0))

        foot = card()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(20, 12, 24, 12)
        fl.setSpacing(8)
        fl.addStretch(1)
        cancel = button("Cancelar")
        cancel.clicked.connect(self.reject)
        save = button("Guardar", variant="primary")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        fl.addWidget(cancel)
        fl.addWidget(save)
        root.addWidget(foot)

    def _shortcut(self):
        make_shortcut(self)

    def _guide(self):
        from .guide import GuideDialog
        dlg = GuideDialog(self.config, self)
        dlg.exec()
        if dlg.changed:
            self.roms.edit.setText(self.config["roms_dir"])
            if self.parent() and hasattr(self.parent(), "reload_games"):
                self.parent().reload_games()

    def _switch_setup(self):
        from .. import switch
        from .switch_dialogs import SwitchSetupDialog
        exe = switch.ryujinx_exe(self.config)
        if not exe:
            QMessageBox.information(self, "Switch", "Esto es para el Ryujinx que trae "
                                    "PokeLauncher. Con otro emulador, pon las claves en el suyo.")
            return
        SwitchSetupDialog(exe, self.config["roms_dir"], self).exec()

    def _check_updates(self):
        """Usa lo escrito ahora mismo (sin guardar) para probar repo y token."""
        from .update_ui import CheckWorker
        tmp = type(self.config).__new__(type(self.config))
        tmp.__dict__.update(self.config.__dict__)
        tmp.data = dict(self.config.data, update_repo=self.update_repo.text().strip())
        self.update_btn.setEnabled(False)
        self.update_state.setText("Comprobando…")
        worker = CheckWorker(tmp)

        def found(rel):
            self.update_state.setText(f"Hay una versión nueva: v{rel.version}. Guarda y pulsa "
                                      "«Actualizar ahora» arriba." if rel else
                                      "Tienes la última versión.")
            if rel and self.parent() and hasattr(self.parent(), "update_banner"):
                self.parent().update_banner.show_release(rel)

        def failed(msg):
            self.update_state.setText(msg)
        worker.found.connect(found)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self.update_btn.setEnabled(True))
        self._worker = worker
        worker.start()

    def accept(self):
        c = self.config
        c["roms_dir"] = self.roms.text()
        c["backups_dir"] = self.backups.text()
        c["auto_backup"] = self.auto.isChecked()
        c["max_backups"] = self.maxb.value()
        c["discord"] = self.discord.isChecked()
        c["azahar_user_dir"] = self.azahar.text()
        c["randomizer_dir"] = self.rando_dir.text()
        c["pkhex_path"] = self.pkhex.text()
        c["cia_decryptor"] = self.cia_tool.text()
        c["update_check"] = self.update_check.isChecked()
        c["update_repo"] = self.update_repo.text().strip()
        c.data.pop("update_token", None)     # ya no se usa (el repositorio es público)
        c["random_dir"] = self.random_dir.text()
        c["radmin_al_salir"] = self.radmin_exit.currentData()
        from .. import netsetup
        nick = netsetup.clean_name(self.nick.text())
        c["online_nick"] = nick
        c["radmin_net"] = self.radmin_net.text().strip()
        c["radmin_net_pass"] = self.radmin_net_pass.text().strip()
        for key, (path, args) in self.emu_fields.items():
            c.emulator(key).update({"path": path.text(), "args": args.text().strip() or "{rom}"})
        c["graphics"] = {
            "gba_shader": self.gba_shader.currentData(),
            "ds_scale": self.ds_scale.currentData(),
            "3ds_scale": self.n3ds_scale.currentData(),
            "3ds_texture_filter": self.n3ds_filter.currentData(),
            "switch_level": self.switch_level.currentData(),
        }
        c.save()
        super().accept()


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


class BackupsDialog(QDialog):
    def __init__(self, game: Game, config: Config, parent=None, can_restore: bool = True):
        super().__init__(parent)
        self.game, self.config = game, config
        self.setWindowTitle(f"Copias de {game.shown}")
        theme.dark_title_bar(self)
        self.setMinimumSize(600, 500)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(16)
        cover = QLabel()
        cover.setPixmap(cover_pixmap(game, 72, 72))
        head.addWidget(cover, 0, Qt.AlignTop)
        txt = QVBoxLayout()
        txt.setSpacing(4)
        txt.addWidget(label("Copias de la partida", "h1"))
        txt.addWidget(label(game.shown, "muted"))
        txt.addStretch(1)
        head.addLayout(txt, 1)
        lay.addLayout(head)
        lay.addSpacing(4)
        self.list = QListWidget()
        self.list.setProperty("plain", "true")
        lay.addWidget(self.list, 1)
        if not can_restore:
            lay.addWidget(label("El juego está abierto. Ciérralo para poder restaurar una copia.", "muted"))

        row = QHBoxLayout()
        row.setSpacing(8)
        self.restore_btn = button("Restaurar esta copia", "history", "primary")
        self.restore_btn.setEnabled(False)
        self.restore_btn.clicked.connect(self.restore)
        folder_btn = button("Abrir carpeta", "folder")
        folder_btn.clicked.connect(self.open_folder)
        close_btn = button("Cerrar")
        close_btn.clicked.connect(self.close)
        row.addWidget(folder_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        row.addWidget(self.restore_btn)
        lay.addLayout(row)
        self.can_restore = can_restore
        self.list.currentRowChanged.connect(
            lambda r: self.restore_btn.setEnabled(self.can_restore and r >= 0))
        self.reload()

    def open_folder(self):
        # Se crea antes: si no existe, se abriría la de arriba, donde no se buscan las copias
        folder = saves.game_backup_dir(self.game, self.config)
        folder.mkdir(parents=True, exist_ok=True)
        open_in_explorer(folder)

    def changeEvent(self, event):
        super().changeEvent(event)
        # Al volver del Explorador puede haber copias nuevas
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            row = self.list.currentRow()
            selected = self.backups[row].path if 0 <= row < len(self.backups) else None
            self.reload()
            for i, b in enumerate(self.backups):
                if b.path == selected:
                    self.list.setCurrentRow(i)

    def reload(self):
        self.list.clear()
        self.backups = saves.list_backups(self.game, self.config)
        for b in self.backups:
            reason = saves.REASONS.get(b.reason, b.reason)
            item = QListWidgetItem(f"{b.label}, {reason[:1].lower()}{reason[1:]} ({_size(b.size)})")
            self.list.addItem(item)
        if not self.backups:
            item = QListWidgetItem("Todavía no hay copias de este juego.")
            item.setFlags(Qt.NoItemFlags)
            self.list.addItem(item)
            self.backups = []

    def restore(self):
        row = self.list.currentRow()
        if row < 0 or row >= len(self.backups):
            return
        b = self.backups[row]
        ok = QMessageBox.question(
            self, "Restaurar partida",
            f"¿Restaurar la copia del {b.label}?\n\n"
            "Tu partida actual se guardará antes en otra copia, por si acaso."
            + ("\n\nEl juego original y sus versiones randomizadas usan la misma partida: cambia en todos."
               if saves.shares_save(self.game) else ""))
        if ok != QMessageBox.Yes:
            return
        try:
            saves.restore_backup(self.game, self.config, b.path)
        except saves.RestoreError as e:
            QMessageBox.warning(self, "No se ha restaurado", f"{e}\n\nTu partida sigue como estaba.")
            self.reload()
            return
        except OSError as e:
            logs.log.exception("Copias: fallo al restaurar")
            QMessageBox.critical(self, "No se ha restaurado",
                                 "Windows no ha dejado escribir la partida. Cierra el emulador, "
                                 "mira que haya espacio en el disco y vuelve a probar.\n\n"
                                 f"Tu partida sigue como estaba.\n\nDetalle: {e}")
            self.reload()
            return
        QMessageBox.information(self, "Listo", "Partida restaurada.")
        self.reload()
