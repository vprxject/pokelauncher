"""Ventana principal: biblioteca, filtros, panel de detalle y lanzamiento."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QProcess, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QMainWindow, QMessageBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import __version__, logs, procs, randomizer, shortcut, updates
from ..catalog import EXTENSIONS
from ..config import APP_DIR, Config, expand
from ..discord import DiscordPresence
from ..romscan import Game, scan, scan_randomized
from . import covers, dialogs, theme, update_ui
from .dialogs import SettingsDialog
from .guide import GuideDialog
from .online_page import OnlinePage
from .rando_page import RandomizerPage
from .ruleta_page import RoulettePage
from .game_actions import GameActionsMixin
from .library_panel import LibraryMixin
from .widgets import Toast, TopBar, app_icon, cover_pixmap


class MainWindow(LibraryMixin, GameActionsMixin, QMainWindow):
    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.games: list[Game] = []
        self.current: Game | None = None
        self.running: dict[str, QProcess] = {}
        self.closing: dict[str, bool] = {}       # juegos cerrándose; True: y después, la sala
        self.launched_at = 0.0
        self.panels: dict = {}         # paneles de locke abiertos, por juego
        self.discord = DiscordPresence(bool(config.data.get("discord", True)), self)
        self.gen_filter: int | str = "all"
        self.mode = "library"          # "library" | "random"

        self.setWindowTitle(f"PokeLauncher {__version__}")
        self.setWindowIcon(app_icon())
        self.resize(1400, 880)
        self.setMinimumSize(1160, 720)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header = TopBar()
        self.header.settings_requested.connect(self.open_settings)
        self.tabbar = self.header.nav
        for text in ("Biblioteca", "Randomizadas", "Randomizar", "Combate online", "Ruleta"):
            self.tabbar.addTab(text)
        self.tabbar.currentChanged.connect(self._on_tab)
        root.addWidget(self.header)
        self.update_banner = update_ui.UpdateBanner()
        self.update_banner.update_clicked.connect(
            lambda: update_ui.start_update(self, self.update_banner.release))
        banner_box = QWidget()
        bl = QVBoxLayout(banner_box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.update_banner)
        banner_box.hide()
        root.addWidget(banner_box)

        self.pages = QStackedWidget()
        root.addWidget(self.pages, 1)            # cada pestaña llega de borde a borde
        library = QWidget()
        body = QHBoxLayout(library)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_screen(), 1)
        body.addWidget(self._build_detail())
        self.pages.addWidget(library)
        self.rando_page = RandomizerPage(config, self)
        self.rando_page.randomized.connect(self._on_randomized)
        self.rando_page.apply_edit = self.apply_rando_edit
        covers.CoverLoader.get().loaded.connect(self._covers_arrived)
        self.rando_page.play_requested.connect(self._play_path)
        self.pages.addWidget(self.rando_page)
        self.online_page = OnlinePage(config, self)
        self.online_page.launch_requested.connect(lambda g: self.launch(g, panel=False))
        self.online_page.launch_fn = self._launch_for_online
        self.pages.addWidget(self.online_page)
        self.ruleta_page = RoulettePage(config, self, is_running=self.save_in_use)
        self.ruleta_page.pkhex_requested.connect(self.open_pkhex)
        self.pages.addWidget(self.ruleta_page)

        # Los mensajes de estado salen como un aviso breve, no en una barra siempre vacía
        self.toast = Toast(central)
        self.statusBar().hide()
        self.statusBar().messageChanged.connect(self.toast.show_text)
        QShortcut(QKeySequence("F5"), self, activated=self.reload_games)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: self.search.setFocus())
        QShortcut(QKeySequence(Qt.Key_Return), self.grid, activated=self.play_current,
                  context=Qt.WidgetShortcut)
        self.reload_games()
        self.ready = True
        QTimer.singleShot(400, self.check_leftovers)
        QTimer.singleShot(600, self._after_start)

    def _after_start(self):
        updates.cleanup_old()
        update_ui.show_result(self)
        if self.config.data.get("update_check", True) and updates.portable():
            self.check_updates()
        self.first_guide()

    def first_guide(self):
        """La guía rápida sale sola una vez, y nunca a quien ya venía jugando."""
        data = self.config.data
        if data.get("guia_vista") or getattr(self, "_updating", False) or not self.isVisible():
            self.offer_shortcut()
            return
        if any(g.get("last_played") for g in data.get("games", {}).values()):
            data["guia_vista"] = True
            self.config.save()
            self.offer_shortcut()
            return
        if QApplication.activeModalWidget():         # hay otro aviso: después
            QTimer.singleShot(1000, self.first_guide)
            return
        data["guia_vista"] = True
        self.config.save()
        self.open_guide()
        self.guide.finished.connect(lambda _r: self.offer_shortcut())

    def offer_shortcut(self):
        """Ofrece una vez el acceso directo con el logo (y otra si dijo que sí y mueve la carpeta)."""
        asked = self.config.data.get("acceso_directo")
        if asked in ("no", str(APP_DIR)) or not shortcut.available() \
                or getattr(self, "_updating", False) or not self.isVisible():
            return
        if QApplication.activeModalWidget() or self.running:       # hay otro aviso: después
            QTimer.singleShot(1000, self.offer_shortcut)
            return
        yes = QMessageBox.question(
            self, "Acceso directo", "¿Creo un acceso directo de PokeLauncher en el Escritorio?\n\n"
            "Lleva el logo y lo abre igual. También puedes crearlo después en Ajustes › General."
            + dialogs.shortcut_note()) == QMessageBox.Yes
        self.config["acceso_directo"] = str(APP_DIR) if yes else "no"
        self.config.save()
        if yes:
            dialogs.make_shortcut(self)

    def open_guide(self, parent=None):
        dlg = GuideDialog(self.config, parent or self)
        dlg.finished.connect(lambda _r: dlg.changed and self.reload_games())
        dlg.open()                                   # sin parar lo demás
        self.guide = dlg

    def changeEvent(self, event):
        """Al volver de copiar las ROMs a la carpeta, salen sin tener que pulsar F5."""
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() \
                and getattr(self, "ready", False):
            QTimer.singleShot(0, self._reload_if_new)

    def _reload_if_new(self):
        if self.running or self.online_page.hosting() or self.rando_page.busy():
            return                                   # con algo en marcha no se toca la lista
        if self._roms_seen() != self._seen:
            self.reload_games()

    def _roms_seen(self) -> set:
        """Qué ROMs hay ahora mismo (nombre y tamaño), en la carpeta y sus subcarpetas directas."""
        root = expand(self.config["roms_dir"]) if self.config["roms_dir"] else None
        seen = set()
        try:
            for f in [*root.glob("*"), *root.glob("*/*")] if root and root.is_dir() else ():
                if f.suffix.lower() in EXTENSIONS and f.is_file():
                    seen.add((str(f), f.stat().st_size))
        except OSError:
            pass
        return seen

    def check_updates(self, on_done=None):
        """Mira en GitHub si hay versión nueva (sin bloquear la ventana)."""
        worker = update_ui.CheckWorker(self.config)

        def found(rel):
            if rel:
                self.update_banner.show_release(rel)
            if on_done:
                on_done(rel, "")

        def failed(msg):
            logs.log.info("Actualizaciones: %s", msg)
            if on_done:
                on_done(None, msg)
        worker.found.connect(found)
        worker.failed.connect(failed)
        worker.finished.connect(worker.deleteLater)
        self._update_worker = worker
        worker.start()

    def quit_for_update(self):
        """Cierra sin preguntar (ya se comprobó que no hay nada abierto) para actualizar."""
        self.shutdown()
        self._updating = True
        QApplication.quit()

    def check_leftovers(self):
        """Al iniciar: procesos de los emuladores/randomizer que siguen vivos de una sesión
        anterior (p. ej. si el launcher se cerró de golpe). Pregunta antes de cerrarlos."""
        found = procs.find_any(self._tool_dirs())
        if not found:
            return
        names = sorted({Path(path).name for _, path in found})
        res = QMessageBox.question(
            self, "Procesos de una sesión anterior",
            "Siguen abiertos programas del launcher de una sesión anterior:\n\n"
            + "\n".join(f"• {n}" for n in names)
            + "\n\nSi no los estás usando, conviene cerrarlos (por ejemplo, una sala de "
            "combate antigua ocupa el puerto). Si estás jugando con alguno, guarda antes.\n\n"
            "¿Cerrarlos ahora?")
        if res == QMessageBox.Yes:
            n = procs.kill_pids(pid for pid, _ in found)
            self.statusBar().showMessage(f"Cerrados {n} procesos de la sesión anterior.", 8000)

    def _tool_dirs(self) -> list[Path]:
        """Carpetas cuyos .exe son «del launcher»: emuladores incluidos y randomizer."""
        dirs = [APP_DIR / "emuladores", expand(self.config.data.get("randomizer_dir", ""))]
        for key in ("gameboy", "nds", "3ds"):
            path = self.config.emulator(key).get("path")
            if path:
                dirs.append(expand(path).parent)
        return [d for d in dirs if str(d) not in ("", ".") and d.is_dir()]

    # --- datos y filtros --------------------------------------------------
    def reload_games(self):
        roms_dir = self.config["roms_dir"]
        azahar = self.config["azahar_user_dir"]
        rdir = randomizer.random_dir(self.config)
        self.header.set_busy(True)
        self._seen = self._roms_seen()
        originals = scan(expand(roms_dir) if roms_dir else None,
                         expand(azahar) if azahar else None, rdir)
        self.games = originals + scan_randomized(rdir)
        for g in self.games:
            if g.randomized:
                g.name = self.config.data["games"].get(g.id, {}).get("name", "")
        self.rando_page.names = {str(g.rom_path): g.name for g in self.games if g.randomized}
        self.header.set_busy(False)
        consoles = len({g.platform for g in originals})
        n_random = len(self.games) - len(originals)
        self.header.set_subtitle(
            f"{len(originals)} juegos en {consoles} consolas" if self.games else "")
        self.tabbar.setTabCount(1, n_random)
        playable = [g for g in self.games if not g.is_cia]     # los .cia aún no se pueden jugar
        self.rando_page.set_games([g for g in originals if not g.is_cia])
        self.online_page.set_games(playable)
        self.ruleta_page.set_games(playable)
        self._update_counts()
        self.apply_filter()
        if self.isVisible():                     # al arrancar no hace falta contarlo
            self.statusBar().showMessage(f"Carpeta escaneada: {len(originals)} ROMs", 4000)

    def _covers_arrived(self):
        """Ha llegado una portada: se repintan las listas y las dos fichas."""
        self.grid.viewport().update()
        self.rando_page.refresh_cover()
        if self.current:
            self.show_game(self.current)

    def _on_tab(self, index: int):
        if index == 4:
            self.pages.setCurrentWidget(self.ruleta_page)
            return
        if index == 2:
            self.pages.setCurrentWidget(self.rando_page)
            return
        if index == 3:
            self.online_page.refresh_network()
            self.pages.setCurrentWidget(self.online_page)
            return
        self.pages.setCurrentIndex(0)
        self.mode = "random" if index == 1 else "library"
        self.current = None
        self._update_counts()
        self.apply_filter()

    def _on_randomized(self, path: str, name: str):
        self.reload_games()
        made = next((g for g in self.games if str(g.rom_path) == path), None)
        if made:
            self.set_random_name(made, name)
        self.statusBar().showMessage(f"ROM randomizada creada: {Path(path).name}", 8000)

    def _play_path(self, path: str):
        if self._select_path(path):
            self.play_current()

    def open_settings(self, page: str = ""):
        if SettingsDialog(self.config, self, games=self.games, tool_dirs=self._tool_dirs(),
                          page=page).exec():
            self.discord.set_enabled(bool(self.config["discord"]))
            self.reload_games()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "detail"):
            self.detail.fit(self.width(), self.height())
            if self.current and self.pages.currentIndex() == 0:
                side = self.detail.cover_side()
                self.d_cover.setPixmap(cover_pixmap(self.current, side, side))

    def closeEvent(self, event):
        if getattr(self, "_updating", False):
            event.accept()
            return
        # Lo que sigue abierto y se va a cerrar con el launcher
        pending = []
        for gid in self.running:
            g = next((x for x in self.games if x.id == gid), None)
            pending.append(f"• {g.shown if g else gid}")
        if self.online_page.hosting():
            pending.append("• La sala de combate online")
        if self.rando_page.busy():
            pending.append("• El randomizer (la ROM que estaba creando se descarta)")
        if pending:
            msg = ("Al cerrar PokeLauncher se cerrará también:\n\n" + "\n".join(pending))
            if self.running:
                msg += ("\n\nLos emuladores se cierran como si pulsaras la X y después se "
                        "hace la copia de la partida.\nGuarda dentro del juego antes por si acaso.")
            box = QMessageBox(QMessageBox.Warning, "Cerrar PokeLauncher", msg, parent=self)
            box.addButton("Cancelar", QMessageBox.RejectRole)
            close_btn = box.addButton("Cerrar todo", QMessageBox.AcceptRole)
            close_btn.setProperty("variant", "primary")
            box.setDefaultButton(close_btn)
            theme.dark_title_bar(box)
            box.exec()
            if box.clickedButton() is not close_btn:
                event.ignore()
                return
        self.shutdown()
        event.accept()

    def shutdown(self):
        """Cierra todo lo que abrió el launcher. Lo que se escape lo cierra Windows al
        terminar el launcher (ver pokedex/procs.py)."""
        self.statusBar().showMessage("Cerrando…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.rando_page.cancel()
            self.online_page.shutdown()
            self.ruleta_page.stop_sound()
            self.ruleta_page.wait_pending()      # no cortar una escritura en la partida
            for gid, proc in list(self.running.items()):
                procs.close_gracefully(proc)   # su «finished» hace la copia final
        finally:
            QApplication.restoreOverrideCursor()
