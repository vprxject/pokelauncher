"""Un juego abierto con su panel: une el acople, el tablero, el atajo y el modo inmersivo.

Todo lo del panel pasa por aquí con red: si algo falla se apunta en el registro, se quita el
panel y el juego sigue como si nada. Nunca sale un diálogo encima de una partida.
"""
from __future__ import annotations

import copy
import functools
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPolygonF
from PySide6.QtWidgets import QWidget

from ..config import Config
from ..logs import log
from .. import pkhex, saves, switch
from ..panel import designs, export, games, store, sync, watcher, winapi
from ..panel.dock import Dock, PanelWindow
from ..panel.pkm67 import Snapshot
from ..romscan import Game
from . import icons, theme
from .panel_sheets import PanelView

PLATFORMS = ("gba", "3ds", "switch")                 # consolas con panel, de momento
CTRL_SHIFT, KEY_L = 0x0002 | 0x0004, 0x4C  # ninguno de los emuladores usa Ctrl+Mayús+L


def available(game: Game | None) -> bool:
    return bool(game) and winapi.AVAILABLE and game.platform in PLATFORMS and not game.is_cia


def guarded(fn):
    @functools.wraps(fn)
    def inside(self, *args):
        try:
            return fn(self, *args)
        except Exception:                                 # noqa: BLE001 - el juego manda
            log.exception("Panel: fallo en %s; se quita y el juego sigue", fn.__name__)
            self.close()
    return inside


class Backdrop(QWidget):
    """El fondo del modo inmersivo: la noche de V Project tapando el escritorio."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, c = self.width(), self.height(), theme.CUT
        p.fillRect(self.rect(), QColor(theme.SINK))
        p.setPen(Qt.NoPen)
        # Los dos brazos de la V, muy tenues y a pantalla completa
        for x, thick, color, way in ((w * .08, w * .17, theme.BG, 1), (w * .92, -w * .17, theme.BG_CUT, -1)):
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([QPointF(x, 0), QPointF(x + thick, 0),
                                     QPointF(x + thick + way * h * c, h), QPointF(x + way * h * c, h)]))
        pix = icons.logo_pixmap(28)
        p.drawPixmap(QRectF(24, h - 52, 28, 28), pix, QRectF(pix.rect()))


class PanelSession(QObject):
    setup_wanted = Signal(object)          # el juego
    closed = Signal()
    _hotkey_pressed = Signal()             # llega desde el hilo del atajo
    _was_read = Signal(object)             # y esto, desde el del lector
    _exported = Signal(tuple)              # y esto, desde el que prepara el equipo

    def __init__(self, game: Game, config: Config, pid: int, parent=None):
        super().__init__(parent)
        self.game, self.config = game, config
        self.over = False
        self.hotkey = self.backdrop = None
        self.prefs = store.settings(config, game.id)
        run, note = store.active(config, game)
        if note:
            run.save_error = note                 # se ve en el panel hasta el siguiente cambio
            log.warning("Panel: %s", note)
        self.view = PanelView(run, self.prefs, lambda: store.list_runs(game.id))
        self.view.order.connect(self._order)
        self._before = ""                     # el diseño que había antes del que acabas de ganar
        self.designs = designs.Tracker(self._design)
        self.designs.follow(run)
        self.view.keyboard.connect(self._keyboard)
        self.window = PanelWindow(self.view)
        self.dock = Dock(self.window, pid, game.platform, self.prefs["side"], self.prefs["width"], self)
        self.dock.strip = self.prefs["strip"]
        self.dock.whole = self.prefs["immersive"]
        self.dock.attached.connect(self._stage)
        self.dock.detached.connect(self._stage)
        self.dock.changed.connect(self._stage)
        self._hotkey_pressed.connect(self.toggle)
        self.hotkey = winapi.HotKey(CTRL_SHIFT, KEY_L, self._hotkey_pressed.emit)
        self._front = self._raised = None
        self._look = QTimer(self, interval=250)
        self._look.timeout.connect(self._watch_front)
        self._look.start()
        self.pid, self.reader, self.last = pid, None, None
        self.sync = sync.Sync(run)
        self._was_read.connect(self._take, Qt.QueuedConnection)
        self._read_game()
        self._exported.connect(self._copy, Qt.QueuedConnection)
        self.dock.start()

    # --- lo que pide el panel
    @guarded
    def _order(self, what: str, value):
        if what == "side":
            self.view.board.side = value
            self.view.board.update()
            self.dock.set_side(value)
        elif what == "width":
            self.dock.set_width(value)
        elif what == "strip":
            self.dock.set_strip(value)
        elif what == "immersive":
            self.dock.set_whole(value)
        elif what == "auto":
            self.prefs["auto"] = value
            self._read_game()
        elif what == "same":                       # «Es la misma partida»
            self.view.close_sheet()
            self.sync.use_this()
            self._take(self.last)
            return
        elif what == "export":
            self._export()
            return
        elif what == "hide":
            self.toggle()
            return
        elif what == "setup":
            self.setup_wanted.emit(self.game)
            return
        elif what == "retry":
            self.use_run(store.next_try(self.view.run))
            return
        elif what == "run":
            run = store.open_run(Path(value))[0]
            run.follow_levels(games.percent_of(self.game))
            self.use_run(run)
            return
        self.prefs[what] = value
        self.config.save()
        self._stage()

    def use_run(self, run):
        if run is not self.view.run:
            store.choose(self.config, self.game.id, run)
            self.view.set_run(run)
            self.view.board.prize = ""
            self.designs.follow(run)
            self.sync = sync.Sync(run)
            if self.last:
                self._take(self.last)

    # --- diseños
    def _design(self, design: str, gained: bool):
        """Has ganado un diseño: se pone solo. O lo ha quitado un «deshacer», y vuelve el de antes."""
        if gained:
            self._before, now = self.prefs["design"], design
        elif self.prefs["design"] == design:
            now = designs.usable(self._before)
        else:
            now = self.prefs["design"]
        self.view.board.prize = f"Nuevo diseño: {designs.title(design)}" if gained else ""
        self.prefs["design"] = now
        self.config.save()
        self.view.board.set_design(now)

    # --- rellenarse solo
    def _read_game(self):
        """Pone o quita el lector, según la opción «Rellenar solo»."""
        if self.reader:
            self.reader.stop()
            self.reader = None
        self.view.board.set_reading("")
        key = self.game.entry.key if self.game.entry else None
        if not self.prefs["auto"] or not watcher.supported(key):
            return
        s = self.view.run.s
        self.reader = watcher.Watcher(
            key, self.pid, self._save_places(), self._was_read.emit,
            self.prefs["spot"], [m["ref"] for m in s["equipo"] + s["reserva"] if m["ref"]])
        self.reader.start()

    def _save_places(self) -> list[Path]:
        places = saves.save_paths(self.game, self.config)
        exe = switch.ryujinx_exe(self.config) if self.game.platform == "switch" else None
        if exe:
            places += switch.game_saves(exe, self.game.title_id or self.game.entry.title_ids[0])
        return places

    @guarded
    def _take(self, snap: Snapshot | None):
        if self.over or not self.reader:
            return
        if snap is None:
            self.view.board.set_reading("nueva")
            return
        self.last = snap
        result = self.sync.take(snap)
        self.view.board.set_reading(result if result != sync.OK else
                                    "directo" if self.reader.live else "guardado")
        if self.reader.spot and self.reader.spot != self.prefs["spot"]:
            self.prefs["spot"] = self.reader.spot      # la próxima vez lo encuentra a la primera
            self.config.save()

    # --- exportar el equipo
    @guarded
    def _export(self):
        """Arrancar PokeBridge tarda un segundo: se hace aparte para no parar el panel."""
        key = self.game.entry.key if self.game.entry else None
        live = list(self.reader.party) if self.reader else []
        state = copy.deepcopy(self.view.run.s)
        self.view.board.set_export("Copiando…")

        def work():
            try:
                save = (watcher.SaveFile(self._save_places(), key).find() if watcher.supported(key)
                        else pkhex.save_file(self.game, self.config))
                done = export.team(key, live, save, state)
            except Exception:                             # noqa: BLE001 - se dice en el botón
                log.exception("Panel: no se ha podido exportar el equipo")
                done = None
            if not self.over:
                self._exported.emit((done,))

        threading.Thread(target=work, daemon=True, name="exportar equipo").start()

    @guarded
    def _copy(self, result: tuple):
        if self.over:
            return
        if result[0] is None:
            self.view.board.set_export("No se ha podido copiar", False)
            return
        text, origin, when = result[0]
        if text:
            QGuiApplication.clipboard().setText(text)
        self.view.board.set_export(export.message(text, origin, when), bool(text),
                                   export.TIPS[origin] if text else "")

    @guarded
    def _keyboard(self, on: bool, give_back: bool):
        if self.dock.hwnd:
            self.dock.typing(on, give_back)

    @guarded
    def toggle(self):
        """Ctrl+Mayús+L: ocultar o volver a enseñar el panel."""
        self.dock.set_hidden(not self.dock.hidden)

    # --- quién está delante
    @guarded
    def _watch_front(self):
        game = self.dock.hwnd
        mine = {game, int(self.window.winId())} if game else set()
        front = winapi.foreground() in mine
        self.hotkey.set(front)
        if front != self._front:
            self._front = front
            self._stage()
        elif self._raised and front and not winapi.is_above(self._raised, int(self.backdrop.winId())):
            self._stage()                      # otra ventana se ha colado: el juego, delante

    @guarded
    def _stage(self):
        """Modo inmersivo: el fondo detrás del juego. Solo tapa la barra de tareas mientras el
        juego está delante; al cambiar de programa, los tres pasan detrás de él."""
        on = self.prefs["immersive"] and self.dock.hwnd and self.dock.state in ("junto", "oculto")
        if not on:
            self._leave_top()
            return
        if self.backdrop is None:
            self.backdrop = Backdrop()
        back, panel, game = int(self.backdrop.winId()), int(self.window.winId()), self.dock.hwnd
        area = winapi.monitor_area(game)
        if winapi.frame(back) != area:
            winapi.move(back, area, wait=True)
        if not self.backdrop.isVisible():
            self.backdrop.show()
            winapi.move(back, area, wait=True)
        behind = [panel, back] if self.window.isVisible() else [back]
        if self._front:
            self._raised = game
            winapi.raise_stack(game, *behind)
        else:
            self._raised = None
            for hwnd in (game, *behind):
                winapi.lower(hwnd)
            # El emulador atiende la orden cuando puede: se ordena cuando ya la ha cumplido
            for ms in (80, 300):
                QTimer.singleShot(ms, self, self._sink)

    @guarded
    def _sink(self):
        """Detrás del programa que esté delante: el juego, el panel y el fondo."""
        front, game = winapi.foreground(), self.dock.hwnd
        if self.over or self._front or not front or not game or not self.backdrop:
            return
        for hwnd in (game, int(self.window.winId()), int(self.backdrop.winId())):
            winapi.stack_behind(hwnd, front)
            front = hwnd

    # --- final
    def close(self):
        if self.over:
            return
        self.over = True
        if self.reader:
            self.reader.stop()
        for step in (self.designs.stop, self._look.stop, self._leave_top, self.dock.stop, self.view.detach,
                     lambda: self.hotkey and self.hotkey.stop(), self.window.deleteLater,
                     lambda: self.backdrop and self.backdrop.deleteLater()):
            try:
                step()
            except Exception:                             # noqa: BLE001
                log.exception("Panel: al cerrarlo")
        self.closed.emit()

    def _leave_top(self):
        if self.backdrop:
            self.backdrop.hide()
            winapi.lower(int(self.backdrop.winId()))
        if self._raised and winapi.exists(self._raised):
            for hwnd in (int(self.window.winId()), self._raised):
                winapi.lower(hwnd)
        self._raised = None
