"""Mantiene el panel pegado a la ventana del emulador, como si fueran una sola.

El panel es una ventana normal del launcher; al emulador no se le modifica nada. Windows avisa
de cada movimiento (`winapi.Watcher`) y un repaso cada medio segundo cubre lo que se escape.

Dos cosas que parecen más cómodas y no se hacen a propósito:
- Meter la ventana del emulador dentro del launcher (SetParent), o hacerla dueña del panel: las
  dos atan la cola de teclado y ratón de ambos programas, así que un fallo del panel pararía el
  juego. En su lugar, el panel se coloca justo detrás de la ventana cuando esta pasa al frente.
- Dar el foco al panel al hacer clic: los botones funcionan sin él. Solo se pide para escribir.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QWidget

from ..logs import log
from . import sizes, winapi
from .sizes import Rect

SETTLE = 6.0            # s en los que el emulador aún cambia su ventana solo (carga el juego)
MAX_ARRANGES = 6
RETRY_MS, MAX_RETRIES = 80, 12


class PanelWindow(QWidget):
    """Ventana del panel: sin bordes, fuera de la barra de tareas y sin quitar el teclado al juego.

    No usa un layout para que el contenido no pueda imponer su ancho: lo decide el acople."""

    def __init__(self, content: QWidget):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)          # aunque la activa sea la del juego
        self.content = content
        content.setParent(self)

    def resizeEvent(self, _):
        self.content.setGeometry(self.rect())


class Dock(QObject):
    attached = Signal()          # el panel ya está junto al juego
    detached = Signal()          # la ventana del juego ha desaparecido
    changed = Signal()           # ha cambiado de sitio, de tamaño o de estado

    def __init__(self, panel: QWidget, pid: int, platform: str, side: str = "right",
                 panel_dip: int | None = None, parent=None):
        super().__init__(parent)
        self.panel, self.pid, self.platform = panel, pid, platform
        self.side, self.panel_dip = side, panel_dip
        self.strip = self.hidden = False
        self.whole = False            # modo inmersivo: cuenta con el monitor entero
        self.hwnd: int | None = None
        self.state = "buscando"       # buscando | junto | oculto | minimizado | completa
        self.plan: sizes.Fit | None = None
        self._watchers: dict[int, winapi.Watcher] = {}
        self._candidate = None
        self._picture = None
        self._dragging = False
        self._fitted: Rect | None = None
        self._normal: Rect | None = None
        self._before_fill: Rect | None = None
        self._panel_dip = panel_dip or sizes.PANEL_MAX      # el ancho con que se colocó
        self._arranges = 0
        self._settle_until = 0.0
        self._goal: Rect | None = None                      # dónde debe acabar la ventana
        self._tries = 0
        self._arrange_later = self._stuck = False
        self._again = QTimer(self, interval=RETRY_MS, singleShot=True)
        self._again.timeout.connect(self._pursue)
        self._clock = QTimer(self, interval=150)
        self._clock.timeout.connect(self._tick)

    # --- vida ---------------------------------------------------------------------------
    def start(self):
        self._clock.start()

    def stop(self):
        self._clock.stop()
        self._again.stop()
        for w in self._watchers.values():
            w.stop()
        self._watchers.clear()
        self.panel.hide()
        self.hwnd = None

    def _tick(self):
        try:
            if self.hwnd is None:
                self._search()
            elif not winapi.exists(self.hwnd):
                self._lose()
            else:
                self._check_picture()
                self.follow()
        except OSError as e:           # el panel puede fallar; el juego, no
            log.warning("Panel: %s", e)

    def _search(self):
        pids = winapi.family(self.pid)
        hwnd = winapi.main_window(pids)
        seen = (hwnd, winapi.frame(hwnd)) if hwnd else None
        if seen is None or seen != self._candidate or winapi.minimized(hwnd):
            self._candidate = seen     # espera a verla dos veces igual: algunas nacen a medias
            return
        self.hwnd = hwnd
        pid = winapi.owner_pid(hwnd)
        self._watchers[pid] = winapi.Watcher(pid, self._on_event)
        self._settle_until = time.monotonic() + SETTLE
        self._arranges = 0
        self._before_fill = None
        self._clock.setInterval(500)
        self.arrange()
        self.attached.emit()

    def _lose(self):
        for w in self._watchers.values():
            w.stop()
        self._watchers.clear()
        self.hwnd = self._candidate = self._picture = None
        self._dragging = self._arrange_later = False
        self._goal = None
        self._again.stop()
        self.panel.hide()
        self._set_state("buscando")
        self._clock.setInterval(150)
        self.detached.emit()

    # --- colocar ------------------------------------------------------------------------
    def arrange(self):
        """Da al juego su mejor tamaño y centra el conjunto en el monitor donde está."""
        if not self.hwnd or winapi.minimized(self.hwnd) or winapi.fullscreen(self.hwnd):
            return
        if winapi.maximized(self.hwnd):
            # Sus bordes no miden lo mismo: primero que deje de estarlo, y luego se mide
            self._arrange_later = True
            self._place(None)
            return
        self._arrange_later = False
        outer, pic = winapi.frame(self.hwnd), winapi.picture(self.hwnd)
        self._picture = pic[0] if pic else None
        chrome = (outer.w - pic[1].w, outer.h - pic[1].h) if pic else (2, 52)
        dpi = winapi.dpi(self.hwnd)
        self.plan = sizes.fit(self.platform, self.area(), chrome, dpi, self.side,
                              self.panel_dip, self.strip)
        self._panel_dip = self.plan.panel.w / dpi
        self._before_fill = None
        self._fitted = self.plan.window
        self._arranges += 1
        self._place(self.plan.window)
        self.follow()

    def _place(self, to: Rect | None):
        """Lleva la ventana a `to` e insiste hasta que esté ahí.

        Una maximizada tarda en dejar de estarlo y algunos emuladores recuperan entonces su
        tamaño anterior: una sola orden se quedaría a medias."""
        self._goal, self._tries = to, 0
        if winapi.maximized(self.hwnd):
            winapi.show(self.hwnd, winapi.SW_SHOWNOACTIVATE)
        elif to:
            winapi.move(self.hwnd, to)
        self._again.start()

    def _pursue(self):
        try:
            if not self.hwnd or not winapi.exists(self.hwnd) or self._dragging:
                self._goal, self._arrange_later = None, False
                return
            self._tries += 1
            late = self._tries >= MAX_RETRIES
            if winapi.maximized(self.hwnd) and not late:
                self._again.start()
                return
            self._stuck = winapi.maximized(self.hwnd)      # no hay manera: no se le insiste más
            if self._arrange_later:
                self._arrange_later = False
                if not late:
                    self.arrange()
                return
            if self._goal and winapi.frame(self.hwnd) != self._goal and not late:
                winapi.move(self.hwnd, self._goal)
                self._again.start()
                return
            self._goal = None                      # ha llegado, o no se deja (tamaño mínimo)
            self.follow()
        except OSError as e:
            log.warning("Panel: %s", e)

    @property
    def _placing(self) -> bool:
        return self._goal is not None or self._arrange_later

    def _check_picture(self):
        """Mientras carga, el emulador puede crear la imagen tarde o cambiar su tamaño solo."""
        if self._dragging or self._placing or self._before_fill or self._arranges >= MAX_ARRANGES:
            return
        now = winapi.picture(self.hwnd)
        fresh = now and now[0] != self._picture
        settling = time.monotonic() < self._settle_until
        if fresh or (settling and self._fitted and winapi.frame(self.hwnd) != self._fitted):
            self.arrange()

    def area(self) -> Rect:
        return (winapi.monitor_area if self.whole else winapi.work_area)(self.hwnd)

    def _panel_w(self) -> int:
        return round(self._panel_dip * winapi.dpi(self.hwnd))

    def _toggle_fill(self):
        """Maximizar: el juego ocupa todo el monitor menos el panel. Otra vez: vuelve a como estaba."""
        back, work, w = self._before_fill, self.area(), self._panel_w()
        if back:
            to, self._before_fill = back, None
        else:
            to = Rect(work.x + (w if self.side == "left" else 0), work.y, work.w - w, work.h)
            self._before_fill = self._normal or to
        self._place(to)

    # --- lo que cuenta Windows ----------------------------------------------------------
    def _on_event(self, event: int, hwnd: int):
        if hwnd != self.hwnd:
            return
        try:
            if event == winapi.EVENT_DESTROY:
                self._lose()
            elif event == winapi.EVENT_FOREGROUND:
                self.follow()
                if self.panel.isVisible():
                    winapi.stack_behind(int(self.panel.winId()), hwnd)
            elif event == winapi.EVENT_MOVESIZE_START:
                self._dragging = True
                self._goal = None
            elif event == winapi.EVENT_MOVESIZE_END:
                self._dragging = False
                self._dropped()
            else:
                self.follow()
        except OSError as e:
            log.warning("Panel: %s", e)

    def _dropped(self):
        """El usuario ha soltado la ventana: se respeta su tamaño y se deja todo a la vista."""
        self._settle_until, self._before_fill = 0.0, None
        window, work, w = winapi.frame(self.hwnd), self.area(), self._panel_w()
        if window.w + w > work.w or window.h > work.h:
            self.arrange()
            return
        inside = sizes.pull_inside(window, w, self.side, work)
        if inside != window:
            winapi.move(self.hwnd, inside, keep_size=True)
        self.follow()

    def follow(self):
        """Pone el panel donde toca según cómo esté la ventana ahora mismo."""
        hwnd = self.hwnd
        if not hwnd or not winapi.exists(hwnd):
            return
        if winapi.minimized(hwnd) or not winapi.visible(hwnd):
            return self._away("minimizado")
        if winapi.fullscreen(hwnd):
            return self._away("completa")
        if self.hidden:
            return self._away("oculto")
        if winapi.maximized(hwnd):
            if not self._placing and not self._stuck:
                self._toggle_fill()        # al quitarlo, Windows avisa y se vuelve a entrar aquí
            return None
        self._stuck = False
        window = winapi.frame(hwnd)
        if not self._before_fill and not self._placing:
            self._normal = window
        target = sizes.beside(window, self._panel_w(), self.side)
        mine = int(self.panel.winId())
        if winapi.frame(mine) != target:
            winapi.move(mine, target, wait=True)
        if not self.panel.isVisible():
            self.panel.show()
            winapi.move(mine, target, wait=True)
            winapi.stack_behind(mine, hwnd)
        self._set_state("junto")

    def _away(self, state: str):
        if self.panel.isVisible():
            self.panel.hide()
        self._set_state(state)

    def _set_state(self, state: str):
        if state != self.state:
            self.state = state
            self.changed.emit()

    # --- órdenes del panel --------------------------------------------------------------
    def set_side(self, side: str):
        self.side = side
        self.arrange()

    def set_strip(self, on: bool):
        """Plegado a una tira: el sitio que deja libre es para el juego."""
        self.strip = on
        self.arrange()

    def set_width(self, dip: int | None):
        self.panel_dip = dip
        self.arrange()

    def set_whole(self, on: bool):
        self.whole = on
        self.arrange()

    def set_hidden(self, on: bool):
        self.hidden = on
        if self.hwnd:
            self.follow()

    def typing(self, on: bool, give_back: bool = True):
        """Para escribir (un mote, por ejemplo) sí hace falta el teclado; al acabar, vuelve.

        `give_back` a False: ya se lo has dado tú a otra ventana."""
        mine = int(self.panel.winId())
        winapi.allow_focus(mine, on)
        if on:
            winapi.give_focus(mine)
        elif self.hwnd and give_back:
            winapi.give_focus(self.hwnd)
