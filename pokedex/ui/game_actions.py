"""Acciones sobre un juego: jugar, instalar .cia, copias, portadas, PKHeX y carpetas."""
from __future__ import annotations

import shlex
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer
from PySide6.QtWidgets import (QFileDialog, QMessageBox)

from .. import graphics, logs, pkhex, procs, rando_edit, saves
from ..config import expand
from ..romscan import Game
from ..panel import store as panel_store
from . import switch_dialogs, cia_dialogs, covers, panel_session, theme
from .dialogs import BackupsDialog
from .panel_setup import PanelSetupDialog
from .rando_view import ApplyDialog, RandoOptionsDialog, ask_name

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
        proc.started.connect(lambda: self.discord.started(g, proc.processId()))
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
        self.discord.finished(game.id)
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

    def save_in_use(self, g: Game) -> bool:
        """¿Está abierto este juego u otro que usa su misma partida (el original o un random)?"""
        return g.id in self.running or any(
            x.id in self.running and saves.same_save(g, x, self.config) for x in self.games)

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
                "• Switch: abre el juego y guarda una vez. Si usas otro emulador o hay varios usuarios en "
                "Ryujinx, menú ⋯ › Elegir carpeta de partida.")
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
                          can_restore=not self.save_in_use(self.current)).exec()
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
        if self.save_in_use(g):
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

    # --- el nombre de una randomizada ---------------------------------------
    def set_random_name(self, g: Game, name: str):
        """Solo es lo que se ve: el archivo, la partida, las copias y el locke siguen con lo suyo."""
        cfg = self.config.game(g.id)
        if name:
            cfg["name"] = name
        else:
            cfg.pop("name", None)
        self.config.save()
        g.name = self.rando_page.names[str(g.rom_path)] = name
        playable = [x for x in self.games if not x.is_cia]
        self.online_page.set_games(playable)
        self.ruleta_page.set_games(playable)
        self.apply_filter()

    def rename_random(self):
        g = self.current
        if not g or not g.randomized:
            return
        name = ask_name(self, g.name)
        if name is not None and name != g.name:
            self.set_random_name(g, name)

    # --- editar una randomizada ---------------------------------------------
    def show_rando_options(self):
        """Con qué opciones se creó la randomizada y, si quiere, a editarlas."""
        g = self.current
        if not g or not g.randomized:
            return
        base, r = rando_edit.original_of(g, self.rando_page.games), g.rando
        if not rando_edit.saved_values(r) and not r.get("settings_string") or not str(r.get("seed", "")).lstrip("-").isdigit():
            why = "No se puede editar: no se guardó con qué opciones y semilla se creó."
        elif not base:
            why = ("Para editarla hace falta el juego original y no está en tu biblioteca. Ponlo otra vez en tu carpeta "
                   "de juegos y pulsa F5.")
        elif self.save_in_use(g):
            why = "Para editarla, guarda y cierra antes el juego."
        elif self.rando_page.busy():
            why = "Se está creando otra ROM. Espera a que termine para editar esta."
        else:
            why = ""
        if RandoOptionsDialog(g, base, why, self).exec() and self.rando_page.edit(g, base):
            self.tabbar.setCurrentIndex(2)

    def _rando_closed(self, g: Game) -> bool:
        """Que nadie tenga abierto el juego mientras se cambia su ROM."""
        while self.save_in_use(g):
            box = QMessageBox(QMessageBox.Information, "Cierra el juego", f"{g.shown} está abierto. Guarda dentro del "
                              "juego, ciérralo y pulsa «Ya está cerrado».", parent=self)
            closed = box.addButton("Ya está cerrado", QMessageBox.AcceptRole)
            box.addButton("Cancelar", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is not closed:
                return False
        return True

    def _copy_before_edit(self, g: Game) -> bool:
        """Copia de la partida. Sin ella (disco lleno, por ejemplo) no se toca la ROM."""
        try:
            saves.create_backup(g, self.config, "editar", skip_if_unchanged=False)
            return True
        except OSError as e:
            logs.log.exception("Editar random: no se pudo copiar la partida")
            QMessageBox.warning(self, "No se ha cambiado nada", f"No he podido copiar tu partida antes: {e}")
            return False

    def apply_rando_edit(self, made: Game, base: Game, new, changed, parts, preset, values, string) -> bool:
        """La ROM editada ya está creada en `new`: enseña qué cambia y, si acepta, la pone en lugar de la suya."""
        if not ApplyDialog(made, changed, parts, self).exec() or not self._rando_closed(made) \
                or not self._copy_before_edit(made):
            return False
        try:
            rando_edit.write_sidecar(new, made, base, preset, values, string)
            rando_edit.replace(made.rom_path, new)
        except OSError as e:
            logs.log.exception("Editar random: no se pudo cambiar la ROM")
            QMessageBox.warning(self, "No se ha cambiado nada", "No he podido cambiar la ROM y se queda la de antes. "
                                f"Mira si la tiene abierta otro programa o si falta espacio en el disco.\n\n{e}")
            return False
        logs.log.info("Editar random: %s cambiada", made.rom_path.name)
        self.reload_games()
        return True

    def undo_rando_edit(self):
        g = self.current
        if not g or not g.randomized or not rando_edit.has_previous(g.rom_path):
            return
        if not self._rando_closed(g) or QMessageBox.question(
                self, "Volver a la ROM de antes",
                "¿Volver a la ROM de antes de la última edición?\n\n"
                "Tu partida sigue por donde vas. La ROM de ahora se guarda, por si quieres volver a ella con este mismo "
                "botón.\n\nSi quieres también la partida de entonces, está en «Ver copias».") != QMessageBox.Yes \
                or not self._copy_before_edit(g):
            return
        try:
            rando_edit.go_back(g.rom_path)
        except OSError as e:
            logs.log.exception("Editar random: no se pudo volver atrás")
            QMessageBox.warning(self, "No se ha cambiado nada", f"No he podido cambiar la ROM: {e}")
            return
        self.reload_games()
        self.statusBar().showMessage("Has vuelto a la ROM de antes de editar.", 6000)

    def delete_random(self):
        g = self.current
        if not g or not g.randomized or g.id in self.running:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Borrar ROM randomizada")
        box.setText(f"¿Borrar «{g.name or g.rom_path.name}»?")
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
        files = [g.rom_path, Path(str(g.rom_path) + ".log"), Path(str(g.rom_path) + ".rando.json"),
                 *rando_edit.previous_files(g.rom_path)]
        if clicked is with_save and g.platform not in ("3ds", "switch"):   # ahí es la del original
            files += [p for p in saves.existing_save_paths(g, self.config) if p.is_file()]
        for f in files:
            try:
                f.unlink(missing_ok=True)
            except OSError as e:
                QMessageBox.warning(self, "No se pudo borrar", f"{f.name}: {e}")
        if not g.rom_path.exists() and self.config.game(g.id).pop("name", None):
            self.config.save()
        self.reload_games()
