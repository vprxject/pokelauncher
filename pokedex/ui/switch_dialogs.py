"""Preparar Ryujinx la primera vez: tus claves y tu firmware (no vienen con PokeLauncher)."""
from __future__ import annotations

import errno
import html
import re
import shutil
import threading
import time
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QMessageBox,
                               QVBoxLayout)

from .. import graphics, switch_graphics
from .. import logs, procs, switch, switch_find, swsh
from ..pkhex import PKHeXError
from . import theme
from .pkhex_dialogs import run_async
from .widgets import Callout, StatusDot, button, label


class SwitchSetupDialog(QDialog):
    """Busca las claves y el firmware en el PC y los pone solo. A mano, si no aparecen."""

    def __init__(self, exe: Path, roms_dir="", parent=None):
        super().__init__(parent)
        self.exe, self.roms_dir = exe, roms_dir
        self.busy = self.waiting = False
        self.step = ""                           # la escribe el hilo; la enseña refresh()
        self.stop = threading.Event()
        self.setWindowTitle("Preparar Switch")
        self.setMinimumWidth(660)
        lay = QVBoxLayout(self)
        lay.setSpacing(16)
        theme.dialog_glyph(self, lay, "key")
        lay.addWidget(label("Preparar Ryujinx", "h1"))
        lay.addWidget(label(
            "Ryujinx necesita las claves y el firmware de tu consola, que no vienen con "
            "PokeLauncher. Los busco en tus ROMs, Descargas, Escritorio, Documentos y otros "
            "emuladores de Switch, y los copio a su sitio. Los originales no se tocan y nada sale "
            "de tu PC.", "muted", wrap=True))

        self.keys_dot, self.keys_text, self.keys_btn = self._row(
            lay, "Claves", "Elegir a mano", "key", self.pick_keys)
        self.fw_dot, self.fw_text, self.fw_btn = self._row(
            lay, "Firmware", "Elegir a mano", "folder", self.pick_firmware)
        self.note = Callout("info", "")
        self.note.setVisible(False)
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.again_btn = button("Buscar otra vez", "refresh")
        self.again_btn.clicked.connect(self.search)
        row.addWidget(self.again_btn)
        row.addStretch(1)
        self.done_btn = button("Listo", variant="primary")
        self.done_btn.clicked.connect(self.accept)
        row.addWidget(self.done_btn)
        lay.addLayout(row)
        self.timer = QTimer(self, interval=700, timeout=self.refresh)
        self.timer.start()
        if self.ready():
            self.refresh()
        else:
            self.search()

    def _row(self, lay, title, btn_text, icon, slot):
        row = QHBoxLayout()
        row.setSpacing(10)
        dot = StatusDot()
        row.addWidget(dot, 0, Qt.AlignTop)
        txt = QVBoxLayout()
        txt.setSpacing(1)
        txt.addWidget(label(title, "h3"))
        sub = label("", "caption", wrap=True)
        txt.addWidget(sub)
        row.addLayout(txt, 1)
        b = button(btn_text, icon)
        b.clicked.connect(slot)
        row.addWidget(b, 0, Qt.AlignVCenter)
        lay.addLayout(row)
        return dot, sub, b

    def ready(self) -> bool:
        return switch.keys_ok(self.exe) and switch.firmware_ok(self.exe)

    def refresh(self):
        k = switch.keys_ok(self.exe)
        f = switch.firmware_ok(self.exe)
        self.keys_dot.set_state("ok" if k else "error")
        self.keys_text.setText("Puestas" if k else "Tu archivo prod.keys (si tienes title.keys "
                                                  "al lado, también se copia)")
        self.fw_dot.set_state("ok" if f else "warn")
        self.fw_text.setText("Instalado" if f else "La carpeta del firmware de tu consola o su "
                                                   ".zip")
        for b in (self.keys_btn, self.fw_btn, self.again_btn):
            b.setEnabled(not self.busy)
        self.again_btn.setVisible(not (k and f))
        self.done_btn.setText("Listo" if k and f else "Seguir sin terminar")
        self.done_btn.set_quiet(not (k and f))
        if self.busy:
            self._note("info", html.escape(self.step))
        elif self.waiting and not procs.find(exe=self.exe):
            self.search()

    # --- automático ---
    def search(self):
        where = switch_find.places(self.roms_dir)
        self._run(lambda: switch.auto_setup(self.exe, where, self._step, self.stop.is_set),
                  self._searched)

    def _step(self, text: str):
        self.step = text

    def _run(self, fn, on_ok):
        if self.busy:
            return
        self.busy, self.waiting, self.step = True, False, "Un momento…"

        def work():
            try:
                return fn()
            except switch.Cancelled:
                return None
            except (OSError, ValueError) as e:
                logs.log.warning("Switch: no se pudo preparar (%s)", type(e).__name__)
                raise PKHeXError(_problem(e)) from e

        def end(show, value):
            self.busy = False
            if not self.stop.is_set():           # si se cerró la ventana, ya da igual
                show(value)
                self.refresh()
        run_async(self, work, lambda r: end(on_ok, r),
                  lambda msg: end(lambda m: self._note("error", html.escape(m)), msg))
        self.refresh()

    def _searched(self, r: switch.Setup):
        lines = []
        if r.keys:
            lines.append(f"Claves copiadas de <b>{_path(r.keys)}</b>.")
        if r.firmware:
            lines.append(f"Firmware copiado de <b>{_path(r.firmware)}</b>.")
        if self.ready():
            self._note("ok", "<br>".join(lines + ["Ya puedes jugar."]))
            return
        if r.open:
            self.waiting = True
            lines.append("He encontrado el firmware, pero Ryujinx está abierto. Ciérralo y lo pongo "
                         "yo solo.")
        else:
            lost = [n for n, ok in (("las claves", switch.keys_ok(self.exe)),
                                    ("el firmware", switch.firmware_ok(self.exe))) if not ok]
            lines.append(f"No encuentro {' ni '.join(lost)}. Pon los archivos de tu consola en "
                         "Descargas o en tu carpeta de ROMs y pulsa Buscar otra vez.")
        lines += [html.escape(e) for e in r.errors[:3]]
        self._note("warn", "<br>".join(lines))

    # --- a mano ---
    def pick_keys(self):
        path, _ = QFileDialog.getOpenFileName(self, "Elegir prod.keys", str(Path.home()),
                                              "Claves (prod.keys);;Todos (*.*)")
        if not path:
            return
        try:
            copied = switch.import_keys(self.exe, Path(path))
            self._note("ok", "Claves puestas: " + ", ".join(copied) + ".")
        except (OSError, ValueError) as e:
            self._note("error", html.escape(_problem(e)))
        self.refresh()

    def pick_firmware(self):
        path = QFileDialog.getExistingDirectory(self, "Carpeta del firmware", str(Path.home()))
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "O el .zip del firmware",
                                                  str(Path.home()), "Firmware (*.zip *.xci)")
        if path:
            self.use_firmware(Path(path))

    def use_firmware(self, path: Path):
        if procs.find(exe=self.exe):
            self._note("warn", "Ryujinx está abierto: ciérralo y vuelve a elegir el firmware.")
            return
        if path.suffix.lower() == ".xci":
            if not switch.keys_ok(self.exe):
                self._note("warn", "Para instalarlo desde un .xci, primero hacen falta las claves.")
                return
            try:
                switch.install_firmware(self.exe, path)
                self._note("info", "Se ha abierto Ryujinx para instalar el firmware: acepta lo que "
                                   "te pregunte y ciérralo cuando acabe. Aquí se marca solo.")
            except (OSError, ValueError) as e:
                self._note("error", html.escape(_problem(e)))
            return

        def work():
            self.step = "Copiando el firmware…"
            source = path
            if path.is_dir():                    # vale elegir una carpeta de más arriba
                inside = switch_find.scan([path], stopped=self.stop.is_set, emulators=False)
                source = (inside.firmware or [path])[0]
            switch.put_firmware(self.exe, source, self.stop.is_set)
            return source
        self._run(work, lambda src: self._note("ok", f"Firmware copiado de <b>{_path(src)}</b>."))

    def _note(self, kind: str, text: str):
        if self.note.isVisibleTo(self) and self.note.text.text() == text:
            return
        self.note.set_kind(kind)
        self.note.set_text(text)
        self.note.setVisible(True)
        QTimer.singleShot(0, lambda: _fit(self))

    def done(self, result):
        self.stop.set()                          # corta la búsqueda o la copia a medias
        self.timer.stop()
        super().done(result)


def _fit(dlg: QDialog):
    """Cuando los avisos ya saben su altura; si no, el texto de arriba sale cortado."""
    dlg.layout().activate()
    dlg.resize(dlg.width(), max(dlg.layout().heightForWidth(dlg.width()),
                                dlg.layout().minimumSize().height()))


ROMFS_GB = 16


def _room(folder: Path) -> str:
    """Aviso si en ese disco no cabe el RomFS; vacío si cabe."""
    try:
        free = shutil.disk_usage(folder).free / 2**30
    except OSError:
        return ""
    if free >= ROMFS_GB:
        return ""
    disk = folder.drive or "ese disco"
    return f"En {disk} quedan {free:.0f} GB libres y hacen falta unos {ROMFS_GB}. "


def _path(path: Path) -> str:
    return html.escape(switch_find.short(path))


def _problem(e: Exception) -> str:
    if isinstance(e, OSError):
        if e.errno == errno.ENOSPC or getattr(e, "winerror", None) == 112:
            return "No queda espacio en el disco. Libera un poco y vuelve a probar."
        return f"No se han podido copiar los archivos ({e.strerror or e}). Vuelve a probar."
    return str(e)


def ensure_ready(window, exe: Path) -> bool:
    """Antes de abrir un juego de Switch: si faltan claves o firmware, se buscan. True si se puede
    jugar."""
    if switch.keys_ok(exe) and switch.firmware_ok(exe):
        return True
    SwitchSetupDialog(exe, window.config["roms_dir"], window).exec()
    return switch.keys_ok(exe)


# --- jugar ------------------------------------------------------------------------------------------
def prepare_launch(window, g) -> Path | None:
    """Deja Ryujinx listo para ese juego (claves, actualización y mod) y devuelve la ROM que hay
    que abrir, o None si no se puede. La versión randomizada es el juego original + un mod."""
    rom = g.rom_path
    if g.randomized:
        rom = Path(g.rando.get("base_rom") or "")
        if not rom.is_file():
            same = [x for x in window.games if x.title_id == g.title_id and not x.randomized]
            if not same:
                QMessageBox.warning(window, "Falta el juego original",
                                    "Esta versión random usa el juego original y no lo encuentro "
                                    "en tu carpeta de ROMs.")
                return None
            rom = same[0].rom_path
    exe = switch.ryujinx_exe(window.config)
    if not exe:
        if g.randomized:
            QMessageBox.warning(window, "Hace falta Ryujinx", "Las versiones random de Switch solo "
                                "funcionan con Ryujinx (Ajustes › Emuladores).")
            return None
        return rom
    if not ensure_ready(window, exe):
        return None
    if procs.find(exe=exe):
        QMessageBox.information(window, "Ryujinx está abierto", "Cierra Ryujinx (guarda antes) y "
                                                                "vuelve a pulsar Jugar.")
        return None
    if g.title_id:
        try:
            switch.no_update_prompt(exe)
            switch.no_own_discord(exe, g.title_id)
            upd = switch.find_update(window.config["roms_dir"], g.title_id)
            if upd:
                switch.use_update(exe, g.title_id, upd)
            if g.randomized and not switch.has_update(exe, g.title_id):
                QMessageBox.warning(window, "Falta la actualización", "La versión random necesita "
                                    "el juego en la 1.3.2 y no encuentro su actualización.")
                return None
            switch.set_mod(exe, g.title_id, g.rom_path if g.randomized else None)
        except (OSError, ValueError) as e:
            logs.log.exception("Switch: no se pudo preparar Ryujinx")
            QMessageBox.critical(window, "No se pudo preparar Ryujinx", str(e))
            return None
        try:
            done = switch_graphics.apply(exe, g.title_id,
                                         graphics.settings(window.config)["switch_level"])
        except OSError:
            logs.log.exception("Switch: no se pudieron poner los ajustes de imagen")
            done = False
        if not done:                             # se juega igual, con la imagen de antes
            window.statusBar().showMessage("No he podido cambiar la imagen de Ryujinx: el juego se "
                                           "abre como estaba.", 10000)
    return rom


# --- datos para randomizar -----------------------------------------------------------------------------
class ExtractDialog(QDialog):
    """Consigue los datos del juego para el randomizer, una sola vez: busca un RomFS ya extraído
    y, si no está, guía la extracción con Ryujinx y lo recoge."""

    def __init__(self, exe: Path, game, roms_dir="", both: bool = False, parent=None,
                 update: bool = True):
        super().__init__(parent)
        self.exe, self.game, self.both = exe, game, both     # both: tiene Espada y Escudo
        self.update = update                     # Ryujinx tiene la actualización del juego
        self.same = 0                            # miradas seguidas sin que cambie nada
        self.said = ""
        self.folder = switch.extract_dir(game.title_id)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.where = [self.folder, *switch_find.emulator_places(exe),
                      *switch_find.places(roms_dir), game.rom_path.parent]
        self.opened = time.time()
        self.seen: dict = {}                     # {carpeta: firma de la última mirada}
        self.found: Path | None = None           # la que se puede usar
        self.focus: tuple | None = None          # (carpeta, juego si se sabe): solo se mira esa
        self.pause = 0.0                         # hasta cuándo no se vuelve a mirar
        self.busy = self.looking = self.finished = False
        self.stop = threading.Event()
        self.setWindowTitle(f"Preparar {game.title} para randomizar")
        self.setMinimumWidth(760)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        theme.dialog_glyph(self, lay, "sparkle")
        lay.addWidget(label(f"Preparar {game.title}", "h1", wrap=True))
        lay.addWidget(label("Solo hace falta una vez. El launcher guarda los pocos MB de tu juego que "
                            "usa el randomizer. Tu juego no se toca.", "muted", wrap=True))
        self.steps = Callout("info", (
            "1. Pulsa <b>Abrir Ryujinx</b>.<br>"
            f"2. Clic derecho en <b>{'Pokémon Shield' if game.title_id == swsh.SHIELD else 'Pokémon Sword'}"
            "</b> › <b>Extraer datos</b> › <b>RomFS</b>.<br>"
            "3. Te pide una carpeta: pega la ruta con <b>Ctrl+V</b> (ya está copiada) y acepta.<br>"
            "4. Cuando Ryujinx diga que ha terminado, ciérralo y vuelve aquí. Lo demás va solo. Ocupa unos 15 GB "
            "mientras tanto; si has usado la ruta copiada, después se borran."))
        if not update:                           # sin ella, Ryujinx sacaría unos datos que no valen
            self.steps.set_kind("warn")
            self.steps.set_text(
                f"Para extraerlo hace falta la <b>actualización 1.3.2</b> de {html.escape(game.title)}: "
                "pon su .nsp en tu carpeta de ROMs, con el identificador …800 en el nombre, y vuelve "
                "a pulsar Randomizar. Si ya tienes el RomFS extraído con ella, lo busco igual.")
        lay.addWidget(self.steps)
        roms = f"tu carpeta de ROMs (<b>{_path(Path(roms_dir))}</b>)" if roms_dir else "tu carpeta de ROMs"
        self.folders = Callout("warn", (
            "<b>¿Otra carpeta?</b> Para que lo detecte, extráelo en una de estas: "
            f"{roms}, <b>Descargas</b>, <b>Escritorio</b> o <b>Documentos</b>."))
        lay.addWidget(self.folders)
        self.state = Callout("info", "Buscando si ya lo tienes extraído en este PC…")
        lay.addWidget(self.state)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.copy_btn = button("Copiar ruta", "copy")
        self.copy_btn.clicked.connect(self._copy)
        self.other_btn = button("Elegir la carpeta a mano…", "folder")
        self.other_btn.clicked.connect(self._other)
        self.open_btn = button("Abrir Ryujinx", "external", "primary")
        self.open_btn.clicked.connect(self._open)
        self.use_btn = button("Usar estos datos", "check", "primary")
        self.use_btn.clicked.connect(self._use_found)
        self.use_btn.setVisible(False)
        self.copy_btn.setVisible(update)
        self.open_btn.setVisible(update)
        self.folders.setVisible(update)
        for b in (self.copy_btn, self.other_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.open_btn)
        row.addWidget(self.use_btn)
        lay.addLayout(row)
        self.timer = QTimer(self, interval=3000, timeout=self.look)
        self.timer.start()
        self.look()

    def _copy(self):
        QApplication.clipboard().setText(str(self.folder))

    def _open(self):
        self._copy()
        little = _room(self.folder)
        if little and QMessageBox.question(
                self, "Poco espacio", f"{little}Si vas a extraerlo en ese disco, libera espacio "
                "antes: si no, se quedará a medias.\n\n¿Abrir Ryujinx de todas formas?"
        ) != QMessageBox.Yes:
            return
        if procs.find(exe=self.exe):
            QMessageBox.information(self, "Ryujinx está abierto", "Ciérralo y vuelve a pulsar "
                                    "Abrir Ryujinx: así le paso la carpeta de tu juego.")
            return
        try:
            switch.no_update_prompt(self.exe)
            added = switch.add_game_dir(self.exe, self.game.rom_path.parent)
        except OSError:
            logs.log.exception("Switch: no se pudo escribir la configuración de Ryujinx")
            added = False
        if not added:
            QMessageBox.warning(self, "Añade la carpeta a mano", "No he podido pasarle la carpeta a "
                                "Ryujinx. Añádela en Opciones › Configuración › Directorios de "
                                f"juegos:\n{self.game.rom_path.parent}")
        import subprocess
        subprocess.Popen([str(self.exe)], cwd=str(self.exe.parent))

    # --- búsqueda ---
    def look(self):
        """Una mirada en segundo plano; el resultado llega a `_looked`."""
        if self.busy or self.looking or self.finished or time.monotonic() < self.pause:
            return
        self.looking = True
        focus = self.focus
        tid = self.game.title_id.upper()

        def work():
            out = []
            start = time.monotonic()
            found = [focus] if focus else switch_find.scan(
                self.where, stopped=self.stop.is_set, emulators=False).romfs
            if not any(swsh.signature(p) and k in (None, tid) for p, k in found):
                found += [f for f in switch_find.scan(
                    switch_find.everywhere(), stopped=self.stop.is_set, emulators=False,
                    depth_max=6).romfs if f not in found]
            for path, known in found:
                if known not in (None, tid):
                    continue
                sig, problem, when = swsh.signature(path), "", 0.0
                if sig:
                    try:
                        swsh.check(path)
                        when = (path / swsh.PERSONAL).stat().st_mtime
                    except (swsh.SwshError, OSError) as e:
                        problem = str(e)
                elif not known:
                    lost = swsh.missing(path)
                    problem = "Le falta: " + ", ".join(Path(x).name for x in lost[:4]) if lost else ""
                if sig or not known:
                    out.append((path, known, sig, problem, when))
            # de este juego seguro > el más reciente
            out.sort(key=lambda c: (c[1] is not None, c[4]), reverse=True)
            return out, bool(procs.find(exe=self.exe)), time.monotonic() - start

        def failed(msg):
            self.looking = False
            if not self.stop.is_set():
                self.pause = time.monotonic() + 10
                self._say("error", f"No he podido buscar el RomFS. {html.escape(msg)}")
        run_async(self, work, self._looked, failed)

    def _looked(self, result):
        self.looking = False
        if self.stop.is_set() or self.busy or self.finished:
            return
        cands, running, took = result
        self.pause = time.monotonic() + min(10, 2 * took)              # que un disco lento no esté siempre ocupado
        was, self.seen = self.seen, {c[0]: c[2] for c in cands}
        good = next((c for c in cands if c[2] and not c[3]), None)
        self.found = good[0] if good else None
        self.same = self.same + 1 if good and was.get(good[0]) == good[2] else 0
        stable = self.same > 0
        fresh = bool(good) and good[4] >= self.opened - 2     # se ha extraído con esto abierto
        doubt = bool(good) and self.both and not (good[1] or fresh or self._ours(good[0]))
        self.focus = (good[0], good[1]) if good and not doubt else None
        self.open_btn.setVisible(self.update and (not good or doubt))
        self.use_btn.setVisible(stable)
        if not good:
            old = next((c for c in cands if c[2]), None)
            if old:
                self._say("warn", f"He encontrado un RomFS en <b>{_path(old[0])}</b>, pero no vale: "
                                  f"{html.escape(old[3])} Sácalo otra vez con el botón Abrir Ryujinx, "
                                  "que ya lleva puesta la actualización.")
            elif cands and running:
                self._say("info", "Ryujinx está extrayendo… Esto se actualiza solo.")
            elif cands:
                self._say("warn", f"En <b>{_path(cands[0][0])}</b> hay un RomFS incompleto. "
                                  f"{html.escape(cands[0][3])}. {_room(cands[0][0])}Vuelve a "
                                  "extraerlo con Ryujinx.")
            else:
                self._say("warn", "No está en este PC todavía. En cuanto lo extraigas, lo recojo: puede "
                                  "tardar un minuto en salir.")
        elif not stable:
            self._say("info", f"Encontrado en <b>{_path(good[0])}</b>. Comprobando que está "
                              "completo…")
        elif doubt:
            self._say("info", f"He encontrado un RomFS en <b>{_path(good[0])}</b>. Tienes Espada y "
                              f"Escudo: úsalo solo si lo sacaste de <b>{html.escape(self.game.title)}"
                              "</b>. Si no, elige otra carpeta a mano.")
        elif running and self._ours(good[0]):    # al terminar se borra: Ryujinx no puede estar usándola
            self._say("ok", "Ya están los datos que hacen falta. Cuando Ryujinx diga que ha "
                            "terminado, ciérralo y sigo solo.")
        elif running and fresh and self.same < 3:    # aún puede estar escribiendo
            self._say("info", f"Encontrado en <b>{_path(good[0])}</b>. Esperando a que Ryujinx "
                              "termine…")
        else:
            self._use_found()

    def _say(self, kind: str, text: str):
        if text != self.said:                    # para saber qué pasó si alguien pide ayuda
            self.said = text
            logs.log.info("Switch, RomFS: %s", re.sub(r"<[^>]+>", "", text))
        self.state.set_kind(kind)
        self.state.set_text(text)
        QTimer.singleShot(0, lambda: _fit(self))

    def _ours(self, folder: Path) -> bool:
        return folder.is_relative_to(self.folder)

    def _other(self):
        path = QFileDialog.getExistingDirectory(self, "Carpeta con el RomFS extraído", str(Path.home()))
        if path:
            romfs = swsh.find_romfs(Path(path))
            if not romfs:
                self.pause = time.monotonic() + 10       # que dé tiempo a leerlo
                self._say("error", "Ahí no está el RomFS: tiene que haber una carpeta «bin» con "
                                   "«pml».")
                return
            self._use(romfs)

    def _use_found(self):
        if self.found:
            self._use(self.found)

    def _use(self, romfs: Path):
        if self.busy or self.finished:
            return
        dest = switch.data_dir(self.game.title_id)
        ours = self._ours(romfs)
        self.busy = True
        for b in (self.use_btn, self.other_btn, self.open_btn):
            b.setEnabled(False)
        self._say("info", "Guardando los datos del randomizer…")

        def work():
            try:
                swsh.import_data(romfs, dest)
            except (swsh.SwshError, OSError) as e:
                raise PKHeXError(_problem(e)) from e    # el que run_async enseña tal cual
            if ours:                      # solo se borra la carpeta que creó el launcher
                shutil.rmtree(self.folder, ignore_errors=True)
            return True

        def ok(_r):
            self.busy, self.finished = False, True
            if ours:
                self.accept()
                return
            for w in (self.steps, self.folders, self.copy_btn, self.other_btn, self.open_btn):
                w.setVisible(False)
            self.use_btn.setText("Seguir")
            self.use_btn.clicked.disconnect()
            self.use_btn.clicked.connect(self.accept)
            self.use_btn.setEnabled(True)
            self.use_btn.setVisible(True)
            self._say("ok", f"Listo. Los datos estaban en <b>{_path(romfs)}</b>. No he borrado nada "
                            "de ahí. Ocupan unos 15 GB: para recuperarlos, borra solo las carpetas "
                            "«bin» y «system_resource».")
            self.adjustSize()

        def failed(msg):
            self.busy, self.found, self.focus = False, None, None
            self.pause = time.monotonic() + 10
            for b in (self.use_btn, self.other_btn, self.open_btn):
                b.setEnabled(True)
            self.open_btn.setVisible(True)
            self._say("error", html.escape(msg))
        run_async(self, work, ok, failed)

    def done(self, result):
        if self.busy:                            # guardando: son unos segundos
            return
        self.stop.set()
        self.timer.stop()
        super().done(QDialog.Accepted if self.finished else result)


def ensure_rando_data(window, g, config) -> bool:
    """Datos del juego listos para randomizar; si faltan, guía la extracción."""
    if not swsh.missing(switch.data_dir(g.title_id)):
        return True
    exe = switch.ryujinx_exe(config)
    if not exe:
        QMessageBox.information(window, "Hace falta Ryujinx", "Para randomizar Espada y Escudo hace "
                                "falta Ryujinx: viene en la versión portable completa (o ponlo en "
                                "Ajustes › Emuladores).")
        return False
    if not ensure_ready(window, exe):
        return False
    upd = switch.find_update(config["roms_dir"], g.title_id)
    if upd:
        switch.use_update(exe, g.title_id, upd)
    both = len({x.title_id for x in window.games
                if x.title_id in swsh.TITLE_IDS and not x.randomized}) > 1
    ExtractDialog(exe, g, config["roms_dir"], both, window,
                  switch.has_update(exe, g.title_id)).exec()
    return not swsh.missing(switch.data_dir(g.title_id))
