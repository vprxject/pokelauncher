"""Acciones sobre un juego: jugar, instalar .cia, copias, portadas, PKHeX y carpetas."""
from __future__ import annotations

import shlex
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer
from PySide6.QtWidgets import (QFileDialog, QMessageBox)

from .. import graphics, logs, pkhex, procs, saves
from ..config import expand
from ..romscan import Game
from ..panel import store as panel_store
from . import switch_dialogs, cia_dialogs, covers, panel_session, theme
from .dialogs import BackupsDialog
from .panel_setup import PanelSetupDialog

CLOSE_WAIT_MS = 10_000             # lo que se espera al emulador antes de preguntar si se fuerza


class GameActionsMixin:
    """Parte de MainWindow (se mezcla en ella: usa sus atributos)."""

    # --- acciones ---------------------------------------------------------
    def play_current(self):
        if self.current:
            self.launch(self.current)

    def play_or_close(self):
        """El botón grande de la ficha: «Jugar» o, con el juego abierto, «Cerrar juego»."""
        g = self.current
        if not g or g.id not in self.running:
            self.play_current()
        elif time.monotonic() - self.launched_at > 1.5:   # no es el segundo clic de un doble clic en «Jugar»
            self.close_game(g)

    def install_cia(self, g: Game):
        title_id = g.title_id
        if cia_dialogs.install_game(g, self.config, self.running, self):
            self.reload_games()
            done = next((x for x in self.games if x.title_id == title_id and not x.is_cia
                         and not x.randomized), None)
            if done:
                self._select_path(str(done.rom_path))

    def launch(self, g: Game, panel: bool = True):
        """`panel`: con el panel de locke, si el juego lo tiene activado."""
        if g and g.is_cia:
            self.install_cia(g)
            return
        if not g or g.id in self.running:
            if g and g.id in self.running:
                self.statusBar().showMessage(f"{g.title} ya está abierto.", 5000)
            return
        emu = self.config.emulator(g.emulator_key)
        exe = expand(emu.get("path", ""))
        if not emu.get("path") or not exe.exists():
            res = QMessageBox.question(
                self, "Falta el emulador",
                f"No hay emulador configurado para {g.platform_name}.\n¿Abrir los ajustes?")
            if res == QMessageBox.Yes:
                self.open_settings()
            return
        if not g.rom_path.exists():
            QMessageBox.warning(self, "ROM no encontrada", f"No existe:\n{g.rom_path}")
            return
        rom = g.rom_path
        if g.platform == "switch":
            rom = switch_dialogs.prepare_launch(self, g)
            if rom is None:
                return

        if self.config["auto_backup"]:
            self._safe_backup(g, "antes")
        try:
            graphics.apply_for(g.emulator_key, self.config)
        except OSError as e:
            self.statusBar().showMessage(f"No se pudieron aplicar los gráficos: {e}", 10000)

        try:
            tokens = shlex.split(emu.get("args") or "{rom}")
        except ValueError:
            tokens = ["{rom}"]
        if not any("{rom}" in t for t in tokens):
            tokens.append("{rom}")
        args = [t.replace("{rom}", str(rom)) for t in tokens]

        proc = QProcess(self)
        proc.setProgram(str(exe))
        proc.setArguments(args)
        proc.setWorkingDirectory(str(exe.parent))
        proc.finished.connect(lambda *_: self._on_finished(g, proc))
        proc.errorOccurred.connect(lambda err: self._on_error(g, proc, err))
        proc.started.connect(lambda: procs.adopt(proc.processId()))
        if panel:
            proc.started.connect(lambda: self.open_panel(g))
        self.running[g.id] = proc
        self.launched_at = time.monotonic()
        logs.log.info("Jugar: %s (%s) con %s", g.title, g.platform, exe.name)
        proc.start()
        self.ruleta_page._update_game_status()

        self.config.game(g.id)["last_played"] = datetime.now().isoformat(timespec="seconds")
        self.config.save()
        self.statusBar().showMessage(f"Jugando a {g.title}…")
        if self.current and self.current.id == g.id:
            self.show_game(g)
        self.model.refresh(g)

    def _launch_for_online(self, g: Game) -> tuple[int | None, bool]:
        """Abre el juego y devuelve (PID del emulador, si se acaba de abrir).

        Si ya estaba abierto no ha leído la sala nueva: hay que conectar a mano."""
        fresh = g.id not in self.running
        if fresh:
            self.launch(g, panel=False)
        proc = self.running.get(g.id)
        if proc is None:
            return None, fresh
        if proc.state() != QProcess.Running:
            proc.waitForStarted(5000)
        return (proc.processId() or None), fresh

    # --- cerrar el juego
    def close_game(self, g: Game):
        """Cierra el emulador como si pulsaras su X, para que guarde. Forzarlo, solo si no responde
        y se confirma."""
        proc = self.running.get(g.id)
        if proc is None or g.id in self.closing:
            return
        room = self.online_page.room_of(g)
        text = "Guarda antes dentro del juego: lo que no hayas guardado se pierde."
        if room == "mia":
            text += ("\n\nTienes una sala online abierta. Si cierras solo el juego, la sala sigue "
                     "abierta para tu amigo.")
        elif room:
            text += "\n\nEstás en una sala online: al cerrar el juego sales de ella."
        box = QMessageBox(QMessageBox.Warning, "Cerrar juego", f"¿Cerrar {g.title}?", parent=self)
        box.setInformativeText(text)
        cancel = box.addButton("Cancelar", QMessageBox.RejectRole)
        only = box.addButton("Cerrar solo el juego" if room == "mia" else "Cerrar juego",
                             QMessageBox.AcceptRole)
        both = box.addButton("Cerrar juego y sala", QMessageBox.AcceptRole) if room == "mia" else None
        box.setDefaultButton(cancel)
        clicked = self._ask_while_open(box, proc)
        if clicked not in (only, both) or self.running.get(g.id) is not proc:
            return
        self.closing[g.id] = clicked is both
        logs.log.info("Cerrar desde el launcher: %s", g.title)
        self.statusBar().showMessage(f"Cerrando {g.title}…")
        proc.terminate()
        QTimer.singleShot(CLOSE_WAIT_MS, lambda: self._close_overdue(g, proc))
        self._refresh_if_current(g)

    def _close_overdue(self, g: Game, proc: QProcess):
        """El emulador no se ha cerrado a tiempo: solo se fuerza si lo dice el usuario."""
        if self.running.get(g.id) is not proc or g.id not in self.closing:
            return
        logs.log.warning("El emulador de %s no se cierra", g.title)
        try:
            saves.create_backup(g, self.config, "cierre")
            copied = bool(saves.existing_save_paths(g, self.config))
        except OSError:
            logs.log.exception("No se pudo copiar la partida antes de forzar el cierre")
            copied = False
        box = QMessageBox(QMessageBox.Warning, "El juego no se cierra",
                          f"{g.title} sigue abierto.", parent=self)
        box.setInformativeText(
            "Mira la ventana del emulador: puede que te esté preguntando algo.\n\n"
            "Forzar el cierre es como quitarle la pila a la consola: pierdes lo que no hayas guardado "
            "y, si estaba guardando justo ahora, la partida puede dañarse. "
            + ("Tienes una copia recién hecha en «Ver copias»." if copied else
               "Ojo: no hay copia de esta partida."))
        leave = box.addButton("Dejarlo abierto", QMessageBox.RejectRole)
        force = box.addButton("Forzar cierre", QMessageBox.DestructiveRole)
        box.setDefaultButton(leave)
        theme.danger_box(box, force)
        clicked = self._ask_while_open(box, proc)
        if self.running.get(g.id) is not proc:
            return                                   # se ha cerrado solo mientras preguntaba
        if clicked is force:
            logs.log.warning("Cierre forzado: %s", g.title)
            proc.kill()
            return
        self.closing.pop(g.id, None)
        self.statusBar().showMessage(f"{g.title} sigue abierto.", 5000)
        self._refresh_if_current(g)

    @staticmethod
    def _ask_while_open(box: QMessageBox, proc: QProcess):
        """Pregunta algo sobre un juego abierto; si se cierra mientras tanto, se quita sola."""
        proc.finished.connect(box.reject)
        box.exec()
        return box.clickedButton()

    # --- panel de locke
    def open_panel(self, g: Game):
        """Pone el panel junto a un juego ya abierto. Si no puede, el juego sigue sin él."""
        proc = self.running.get(g.id)
        if (proc is None or g.id in self.panels or not panel_session.available(g)
                or not panel_store.settings(self.config, g.id)["on"]):
            return
        try:
            session = panel_session.PanelSession(g, self.config, proc.processId(), self)
        except Exception:                                  # noqa: BLE001
            logs.log.exception("Panel: no se ha podido abrir")
            self.statusBar().showMessage("El panel no se ha podido abrir. El juego sigue igual.", 8000)
            return
        session.setup_wanted.connect(self.setup_panel)
        session.closed.connect(lambda: self.panels.pop(g.id, None))
        self.panels[g.id] = session

    def close_panel(self, g: Game):
        session = self.panels.pop(g.id, None)
        if session:
            session.close()

    def toggle_panel(self, on: bool):
        g = self.current
        if not g:
            return
        panel_store.settings(self.config, g.id)["on"] = on
        self.config.save()
        if on:
            self.open_panel(g)
        else:
            self.close_panel(g)
        self.show_game(g)

    def setup_panel(self, game: Game | None = None):
        g = game or self.current
        if not g:
            return
        self.showNormal() if self.isMinimized() else None
        self.activateWindow()
        dlg = PanelSetupDialog(g, self.config, self)
        if dlg.exec() and g.id in self.panels:
            self.panels[g.id].use_run(dlg.run)
        self._refresh_if_current(g)

    def _on_error(self, game: Game, proc: QProcess, err):
        if err == QProcess.FailedToStart:
            logs.log.error("No se pudo abrir el emulador de %s: %s", game.title, proc.errorString())
            self.running.pop(game.id, None)
            self.closing.pop(game.id, None)
            self.close_panel(game)
            QMessageBox.critical(self, "No se pudo abrir el emulador", proc.errorString())
            self._refresh_if_current(game)

    def _on_finished(self, game: Game, proc: QProcess):
        code = proc.exitCode()
        if proc.exitStatus() == QProcess.CrashExit or code not in (0, 1):
            logs.log.warning("El emulador de %s se cerró con código %s", game.title, code)
        else:
            logs.log.info("Cerrado: %s", game.title)
        self.running.pop(game.id, None)
        close_room = self.closing.pop(game.id, False)
        self.close_panel(game)
        self.model.refresh(game)
        proc.deleteLater()
        msg = f"{game.title} cerrado."
        if self.config["auto_backup"]:
            if self._safe_backup(game, "despues"):
                msg += " Partida copiada."
        self.statusBar().showMessage(msg, 8000)
        self._refresh_if_current(game)
        self.ruleta_page._update_game_status()
        if close_room:
            self.online_page.stop_room()

    def _refresh_if_current(self, game: Game):
        if self.current and self.current.id == game.id:
            self.show_game(game)

    def _safe_backup(self, game: Game, reason: str, skip_if_unchanged: bool = True):
        try:
            return saves.create_backup(game, self.config, reason, skip_if_unchanged)
        except OSError as e:
            self.statusBar().showMessage(f"No se pudo copiar la partida: {e}", 10000)
            return None

    def backup_current(self):
        g = self.current
        if not g:
            return
        if not saves.existing_save_paths(g, self.config):
            QMessageBox.information(
                self, "Sin partida",
                "No he encontrado la partida de este juego.\n\n"
                "• GB/GBA/DS: el .sav debe estar junto a la ROM con el mismo nombre.\n"
                "• 3DS: revisa la carpeta de usuario de Azahar en Ajustes.\n"
                "• Switch u otros: botón ⋯ › Elegir carpeta de partida.")
            return
        path = self._safe_backup(g, "manual")
        if path:
            self.statusBar().showMessage(f"Copia creada: {path.name}", 6000)
        else:
            self.statusBar().showMessage("La partida no ha cambiado desde la última copia.", 6000)
        self.show_game(g)

    def open_backups(self):
        if self.current:
            BackupsDialog(self.current, self.config, self,
                          can_restore=self.current.id not in self.running).exec()
            self.show_game(self.current)

    def open_pkhex(self, game: Game | None = None):
        g = game or self.current
        if not g:
            return
        exe = pkhex.pkhex_path(self.config)
        if not exe:
            QMessageBox.information(
                self, "Falta PKHeX",
                "No encuentro PKHeX. La versión portable lo trae en emuladores/PKHeX; si lo "
                "tienes en otro sitio, elígelo en Ajustes › Emuladores.")
            return
        if g.id in self.running:
            QMessageBox.warning(
                self, "El juego está abierto",
                f"Cierra {g.title} antes de editar la partida: el emulador la sobrescribiría "
                "al guardar.")
            return
        path = pkhex.save_file(g, self.config)
        args = []
        if path:
            self._safe_backup(g, "pkhex", skip_if_unchanged=False)
            args = [str(path)]
        elif QMessageBox.question(
                self, "Sin partida",
                pkhex.missing_save_hint(g) + "\n\n¿Abrir PKHeX de todas formas?") != QMessageBox.Yes:
            return
        proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key, value in pkhex.dotnet_env().items():
            if key.startswith("DOTNET"):
                env.insert(key, value)
        proc.setProcessEnvironment(env)
        proc.setProgram(str(exe))
        proc.setArguments(args)
        proc.setWorkingDirectory(str(exe.parent))
        ok, _pid = proc.startDetached()
        logs.log.info("PKHeX: %s (%s)", g.title, "abierto" if ok else "no se pudo abrir")
        if not ok:
            QMessageBox.warning(self, "PKHeX", f"No se pudo abrir PKHeX:\n{exe}")
            return
        self.statusBar().showMessage(
            f"PKHeX abierto con la partida de {g.title}. Al acabar, exporta la partida "
            "(Ctrl+E) encima del mismo archivo y cierra PKHeX antes de jugar.", 15000)
        if self.current is g:
            self.show_game(g)

    def change_cover(self):
        g = self.current
        path, _ = QFileDialog.getOpenFileName(
            self, "Elegir portada", str(Path.home()), "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            covers.set_custom_cover(g, Path(path))
            self.model.refresh(g)
            self.show_game(g)

    def remove_cover(self):
        covers.remove_custom_cover(self.current)
        self.model.refresh(self.current)
        self.show_game(self.current)

    def choose_save_dir(self):
        g = self.current
        path = QFileDialog.getExistingDirectory(self, f"Carpeta de partida de {g.title}")
        if path:
            self.config.game(g.id)["save_dir"] = str(Path(path))
            self.config.save()
            self.show_game(g)

    def reset_save_dir(self):
        self.config.game(self.current.id).pop("save_dir", None)
        self.config.save()
        self.show_game(self.current)

    def choose_roms_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Carpeta de ROMs")
        if path:
            self.config["roms_dir"] = str(Path(path))
            self.config.save()
            self.reload_games()

    def delete_random(self):
        g = self.current
        if not g or not g.randomized or g.id in self.running:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Borrar ROM randomizada")
        box.setText(f"¿Borrar «{g.rom_path.name}»?")
        box.setInformativeText("Sus copias de seguridad se conservan en la carpeta de copias.")
        only_rom = box.addButton("Borrar ROM", QMessageBox.AcceptRole)
        with_save = box.addButton("Borrar ROM y partida", QMessageBox.DestructiveRole)
        cancel = box.addButton("Cancelar", QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        theme.danger_box(box, only_rom, with_save)
        box.exec()
        clicked = box.clickedButton()
        if clicked not in (only_rom, with_save):
            return
        files = [g.rom_path, Path(str(g.rom_path) + ".log"), Path(str(g.rom_path) + ".rando.json")]
        if clicked is with_save and g.platform not in ("3ds", "switch"):   # ahí es la del original
            files += [p for p in saves.existing_save_paths(g, self.config) if p.is_file()]
        for f in files:
            try:
                f.unlink(missing_ok=True)
            except OSError as e:
                QMessageBox.warning(self, "No se pudo borrar", f"{f.name}: {e}")
        self.reload_games()
