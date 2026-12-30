"""El tablero del panel de locke: vidas, límite, gimnasios, equipo y cementerio.

Se pinta entero en paintEvent a partir del estado (`Run.s`) y, al pintar, apunta qué zonas se
pueden pulsar. Así lo que se ve y lo que responde al ratón no pueden separarse. Lo que haces
aquí entra por `Run.apply`, igual que entrará lo automático.

Se adapta al sitio: con poca altura las medallas se juntan y el equipo pasa a dos columnas.

Cuando pasa algo hay un «momento» animado (panel_moments.py), de uno en uno. Para no quitarle
fuerza al juego, mientras dura solo se repinta su trozo: lo demás sale de una foto (`_photo`), y
cuanto más le cueste al ordenador pintar, menos imágenes por segundo.

El «fondo animado» (el del diseño y las llamas) va aparte y sin prisa: tres capas, el fondo quieto,
lo que se mueve y una foto de los bloques (`_front`), y solo se repinta donde algo se mueve.
"""
from __future__ import annotations

import math
import time
from typing import Callable, NamedTuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap, QPolygonF, QRegion
from PySide6.QtWidgets import QToolTip, QWidget

from ..logs import log
from ..panel import games, store
from ..panel.state import ALIVE, FAINTED, FALLEN, KINDS, TEAM_MAX, Run, name_of
from . import panel_designs, panel_styles
from . import panel_draw as d
from . import panel_moments as M
from . import theme as T
from .icons import logo_pixmap
from .sprites import SpriteCache
from .widgets import short_name, slab

EXPORT_TIP = "Copia el equipo para pegarlo en Pokémon Showdown"
LOW = 700             # por debajo de esta altura, todo más junto
ROW_MIN, ROW_MAX = 54, 96
GRAVES_SHOWN = 4
FRAME_MS, FRAME_MAX = 16, 60     # entre imagen e imagen de una animación
GLASS = .78           # con un diseño puesto, cuánto tapan los bloques: detrás se ve la imagen
CALM_MS, CALM_MAX = 45, 125      # lo mismo, con el fondo animado: de 22 a 8 por segundo
CALM_SHARE = 9        # cada imagen del fondo, como mucho una parte de estas del tiempo
LIVES_SHOWN = 30      # con más, las llamas se salen por el borde


class Zone(NamedTuple):
    rect: QRectF
    key: str
    click: Callable | None
    tip: str


class Board(QWidget):
    asked = Signal(str, str)        # (qué, de quién): menu, mas, otra, anadir, pokemon, tumba, plegar, exportar,
                                    # reintentar

    def __init__(self, run: Run, side: str = "right", parent=None):
        super().__init__(parent)
        self.run, self.side = run, side
        self.strip = False
        self.graves_open = False
        self.graves_from = 0
        self.zones: list[Zone] = []
        self.hover = ""
        self._mouse: QPointF | None = None
        self._images: dict[str, QPixmap | None] = {}
        self.design = ""                     # el diseño de fondo; vacío, el de siempre
        self.prize = ""                      # el que acabas de desbloquear, para decirlo con la Liga
        self._style: dict | None = None      # cómo es, según estilos.json
        self._back: tuple = ()               # el fondo ya pintado: (de qué, Scene)
        self.reading = ""                    # "", "guardado", "directo", "otra", "espera" o "nueva"
        self._export = ("", True, "")        # qué ha pasado al exportar: texto, si ha ido bien y detalle
        self._export_clock = QTimer(self, singleShot=True, interval=6000)
        self._export_clock.timeout.connect(lambda: self.set_export(""))
        self.animate = True
        self.play: Callable[[str], None] | None = None       # le llega qué ha pasado, para el sonido
        self.moment: M.Moment | None = None
        self._queue: list[M.Moment] = []
        self._ms = 0.0                       # por dónde va el momento
        self._cost = 0.0                     # ms que cuesta pintar una imagen
        self._photo: QPixmap | None = None
        self._still = False                  # repintando solo un trozo: las zonas ya están apuntadas
        self._blocks: dict = {}              # trozo -> (sitio, cómo se pinta)
        self._spots: dict = {}               # Pokémon -> sitio de su imagen; y el PC
        self._numbers: dict[str, QPointF] = {}
        self._clock = QTimer(self, timerType=Qt.PreciseTimer)
        self._clock.timeout.connect(self._tick)
        self.live, self.covered = True, False     # «Fondo animado», y si hay una hoja encima
        self._now = 0.0                      # segundo del bucle del fondo
        self._front: QPixmap | None = None   # los bloques, sin fondo ni llamas
        self._shade: QPixmap | None = None   # dónde hay bloques y cuánto rebajan lo de debajo
        self._caps: QPainter | None = None
        self._apart = False                  # pintando esa foto: las llamas se guardan en _fires
        self._fires: list = []               # (sitio, cómo se pinta)
        self._dirty = QRegion()              # lo que ocupaba lo que se mueve en la última imagen
        self._calm_cost = self._calm_late = self._calm_last = 0.0
        self._calm = QTimer(self, interval=CALM_MS)
        self._calm.timeout.connect(self._breathe)
        self.setAttribute(Qt.WA_OpaquePaintEvent)      # lo pinta todo: que no se borre antes
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)
        self._seen = M.facts(run)
        run.listeners.append(self._changed)
        SpriteCache.get().loaded.connect(self._sprite_ready)
        panel_designs.DesignCache.get().loaded.connect(self._design_ready)

    def set_run(self, run: Run):
        self.detach()
        self.run = run
        run.listeners.append(self._changed)
        self._seen, self.graves_open, self.graves_from = M.facts(run), False, 0
        self._quiet()
        self._images.clear()
        self.update()

    def set_design(self, design: str):
        self.design, self._back, self._style = design, (), panel_styles.style(design)
        self.update()

    def _design_ready(self, design: str):
        if design == self.design:
            self._back = ()
            self.update()

    def _backdrop(self, p: QPainter):
        """El fondo del diseño, guardado a su tamaño: se repinta con cada movimiento del ratón."""
        scene = self._scene()
        p.drawPixmap(QPointF(0, 0), scene.pix)
        if self._alive():
            scene.paint(p, self._now)

    def _scene(self) -> panel_styles.Scene:
        what = (self.design, self.width(), self.height(), self.devicePixelRatioF(), not self._alive())
        if not self._back or self._back[0] != what:
            self._back = (what, panel_designs.scene(*what))
        return self._back[1]

    def _pane(self, p: QPainter, shape: QPolygonF | QRectF, color: str, line: str | None = None):
        """El fondo de un bloque; sin color, el de un hueco: con un diseño detrás hace falta, o no se lee.

        Debajo, lo que brilla del diseño se rebaja al «tope» de su estilo: así el texto siempre contrasta."""
        if isinstance(shape, QRectF):
            shape = QPolygonF(shape)
        if self._style:
            q = self._caps if self._apart else p
            q.save()
            q.setCompositionMode(QPainter.CompositionMode_Darken)
            d.poly(q, shape, self._style["tope"])
            q.restore()
        fill = self._see(color or T.BG, not color) if color or self.design else None
        d.poly(p, shape, fill, line, 1.4)

    def _faint(self) -> str:
        """La tinta más tenue, que con un diseño detrás no puede serlo tanto."""
        return T.MUTED if self._style else T.FAINT

    def _see(self, color: str, empty: bool = False) -> str:
        """El color de un bloque: con un diseño puesto, teñido y dejando ver algo del fondo."""
        if not self.design:
            return color
        if not self._style:
            return panel_designs.glass(color, GLASS)
        return panel_designs.glass(self._solid(color, .6), self._style["opacidad"] - .12 * empty)

    def _solid(self, color: str, much: float = .4) -> str:
        """El mismo color, teñido con el del juego."""
        return T.mix(color, self._style["bloque"], much) if self._style else color

    # --- fondo animado
    def _alive(self) -> bool:
        return self.live and self.animate and not self.strip

    def _breathe(self):
        """Una imagen del fondo animado. En un momento se queda quieto: manda la animación."""
        now = time.perf_counter()
        gone, self._calm_last = (now - self._calm_last) * 1000, now
        if not self._alive() or self.covered or not self.isVisible() or self.window().isMinimized():
            self._calm.stop()
            return
        if self.moment or self._front is None:
            return
        late = max(0.0, gone - self._calm.interval())        # el ordenador no llega: que respire
        self._calm_late = .8 * self._calm_late + .2 * min(late, 200)
        self._now = (self._now + min(gone, 200) / 1000) % panel_styles.LOOP
        self._calm.setInterval(int(max(CALM_MS, min(
            CALM_MAX, max(self._calm_cost * CALM_SHARE, CALM_MS + 2 * (self._calm_late - 20))))))
        was, self._dirty = self._dirty, self._moving()
        super().update(self._dirty + was)

    def _moving(self) -> QRegion:
        out = self._scene().region(self._now) if self.design else QRegion()
        for rect, _ in self._fires:
            out += rect.toAlignedRect()
        return out

    def _start_calm(self):
        if not self._calm.isActive() and self._alive() and not self.covered and self.isVisible():
            self._calm_last = time.perf_counter()
            self._calm.start()

    def _layers(self, p: QPainter):
        """El tablero con el fondo animado: fondo, luces, bloques y llamas."""
        k = self.devicePixelRatioF()
        size = QSize(max(1, round(self.width() * k)), max(1, round(self.height() * k)))
        if self._front is None or self._front.size() != size:
            pix = QPixmap(size)
            pix.setDevicePixelRatio(k)
            if self.design:
                pix.fill(Qt.transparent)
            self.zones, self._still, self._fires, self._apart = [], False, [], True
            shade = None
            if self._style:
                shade = QPixmap(size)
                shade.setDevicePixelRatio(k)
                shade.fill(QColor("#FFFFFF"))
                self._caps = QPainter(shade)
                self._hints(self._caps)
            q = QPainter(pix)
            self._hints(q)
            try:
                self._all(q)
            finally:
                q.end()
                if self._caps:
                    self._caps.end()
                self._apart, self._caps = False, None
            self._front, self._shade = pix, shade
        if self.design:
            self._backdrop(p)
        if self._shade:
            p.setCompositionMode(QPainter.CompositionMode_Darken)
            p.drawPixmap(QPointF(0, 0), self._shade)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.drawPixmap(QPointF(0, 0), self._front)
        self._still = True
        for _, paint in self._fires:
            paint(p)
        self._still = False

    def _flame(self, p, *a, n=0, **k):
        d.flame(p, *a, t=self._now if self._alive() else None, n=n, **k)

    def set_reading(self, how: str):
        if how != self.reading:
            self.reading = how
            self.update()

    def set_export(self, text: str, good: bool = True, tip: str = ""):
        """Lo que dice el botón de exportar durante unos segundos."""
        self._export = (text, good, tip)
        self._export_clock.stop()
        if text and not text.endswith("…"):
            self._export_clock.start()
        self.update()

    def _note(self) -> tuple[str, Callable | None]:
        """Lo que hay que saber ahora mismo, y qué se abre al pulsarlo."""
        error = getattr(self.run, "save_error", "")
        if error:
            return error, None
        if self.reading == "otra":
            return "¿Has empezado otra partida?", self._ask("otra")
        if self.reading == "espera":
            return "Empieza partida nueva en el juego", self._ask("otra")
        if self.reading == "nueva" and not self.run.s["equipo"]:
            return "¿No sale tu equipo? Guarda una vez", None
        return "", None

    def detach(self):
        if self._changed in self.run.listeners:
            self.run.listeners.remove(self._changed)

    def _sprite_ready(self, _key: str):
        d.forget_missing()
        self.update()

    def update(self, *where):
        """Sin decir dónde, es que ha cambiado algo: la foto ya no vale."""
        if not where:
            self._photo = self._front = None
        super().update(*where)

    # --- momentos: una animación corta, dentro del panel --------------------------------------
    def _changed(self, event: dict):
        before, self._seen = self._seen, M.facts(self.run)
        if event["tipo"] in ("deshacer", "configuracion"):
            self._quiet()
        elif self.isVisible():
            new = M.between(before, self._seen)
            if not self.animate:
                if new and self.play:
                    self.play(new[-1].kind)
                new = []
            for m in new:
                if m.kind == "pc":                       # si estaba en el equipo, sale de su fila
                    m.starts = {i: self._spots[i] for i in m.who if i in before.team and i in self._spots}
                if not self._again(m, event):
                    M.enqueue(self._queue, m)
            if self._queue and not self.moment:
                self._next_moment()
        self.update()

    def _again(self, m: M.Moment, event: dict) -> bool:
        """Subes varios niveles seguidos con el ratón: la misma animación, con el número nuevo."""
        now = self.moment
        if not (now and event["origen"] == "manual" and now.kind == m.kind == "nivel"
                and m.who.keys() <= now.who.keys()):
            return False
        now.who.update({i: (now.who[i][0], new) for i, (_, new) in m.who.items()})
        return True

    def _quiet(self):
        """Nada que celebrar: se corta lo que hubiera."""
        self._queue.clear()
        self.moment = None
        self._clock.stop()

    def hideEvent(self, e):
        if getattr(self, "moment", None):           # Qt también avisa al deshacerse del panel
            self._quiet()
        super().hideEvent(e)

    def _next_moment(self):
        self.moment = self._queue.pop(0) if self._queue else None
        self._ms = 0.0
        if self.moment:
            self._last = time.perf_counter()
            self._clock.start(FRAME_MS)
            if self.play:
                self.play(self.moment.kind)
        else:
            self._clock.stop()
        self.update()

    def _tick(self):
        now = time.perf_counter()
        # Si se amontonan, un poco más deprisa. Y tras un parón no se salta la animación entera
        self._ms += min(120.0, (now - self._last) * 1000) * min(2.5, 1 + .3 * max(0, len(self._queue) - 1))
        self._last = now
        if self._ms >= self.moment.length:
            self._next_moment()
            return
        self._clock.setInterval(int(max(FRAME_MS, min(FRAME_MAX, self._cost * 5))))
        super().update(self._area().toAlignedRect())

    def _at(self, kind: str, who) -> float:
        """Avance (0 a 1) del momento si va de esto; 1 si no hay nada en marcha.

        Mientras espera su turno en la cola vale 0: aún se ve como estaba."""
        if self.moment and self.moment.kind == kind and who in self.moment.who:
            return self.moment.part(who, self._ms)
        return 0.0 if any(m.kind == kind and who in m.who for m in self._queue) else 1.0

    def _waiting(self, who, *kinds: str):
        """Lo que se enseña todavía de `who`, si el cambio aún no se ha visto. Si no, None."""
        for m in (self.moment, *self._queue):
            if m and m.kind in kinds and who in m.who and (
                    m is not self.moment or m.part(who, self._ms) < M.TURN[m.kind]):
                return m.who[who][0]
        return None

    def _playing(self) -> list:
        """Los trozos del tablero que se mueven en este momento."""
        m = self.moment
        if m.kind in ("derrota", "liga"):
            return []
        keys = [M.PC] if m.kind == "pc" else ["gimnasios"] if m.kind == "medalla" else list(m.who)
        return [k for k in keys if k in self._blocks]

    def _area(self) -> QRectF:
        """Lo que hay que repintar en cada imagen."""
        m, whole = self.moment, QRectF(self.rect())
        if self.strip or self._photo is None or m.kind in ("derrota", "liga"):
            return whole
        r = QRectF()
        for k in self._playing():
            r |= self._blocks[k][0].adjusted(-60, -60, 60, 60)
        if m.kind == "captura":
            r = r.adjusted(-60, -70, 0, 0)
        elif m.kind in ("saca", "pc") and M.PC in self._spots:
            for s in (self._spots[M.PC], *m.starts.values(), *(self._spots[k] for k in m.who if k in self._spots)):
                r |= s.adjusted(-60, -110, 60, 60)
            if len(m.starts) < len(m.who):               # viene de fuera, por la izquierda
                r |= QRectF(0, self._spots[M.PC].y() - 260, self.width() * .7, 300)
        return r & whole

    # --- ratón --------------------------------------------------------------------------------
    def _zone(self, r: QRectF, key: str, click: Callable | None = None, tip: str = "") -> bool:
        """Apunta una zona. Devuelve si el ratón está encima."""
        if not self._still:
            self.zones.append(Zone(r, key, click, tip))
        return self._mouse is not None and r.contains(self._mouse)

    def _find(self, pos: QPointF) -> Zone | None:
        return next((z for z in reversed(self.zones) if z.rect.contains(pos)), None)

    def mouseMoveEvent(self, e):
        self._mouse = e.position()
        z = self._find(self._mouse)
        key = z.key if z else ""
        if key != self.hover:
            self.hover = key
            self.setCursor(Qt.PointingHandCursor if z and z.click else Qt.ArrowCursor)
            QToolTip.hideText()
            self.setToolTip(z.tip if z else "")
        self.update()

    def leaveEvent(self, _):
        self._mouse, self.hover = None, ""
        self.update()

    def mouseReleaseEvent(self, e):
        z = self._find(e.position())
        if e.button() == Qt.LeftButton and z and z.click and z.key == self._pressed:
            z.click()
        self._pressed = ""

    _pressed = ""

    def mousePressEvent(self, e):
        z = self._find(e.position())
        self._pressed = z.key if z else ""

    def wheelEvent(self, e):
        n = len(self.run.s["cementerio"])
        if self.graves_open and n > GRAVES_SHOWN:
            step = -1 if e.angleDelta().y() > 0 else 1
            self.graves_from = max(0, min(n - GRAVES_SHOWN, self.graves_from + step))
            self.update()

    def click(self, key: str) -> bool:
        """Pulsa una zona por su nombre (para las pruebas)."""
        z = next((z for z in reversed(self.zones) if z.key == key and z.click), None)
        if z:
            z.click()
        return z is not None

    def _do(self, kind: str, **data):
        return lambda: self.run.apply({"tipo": kind, **data})

    def _ask(self, what: str, who: str = ""):
        return lambda: self.asked.emit(what, who)

    # --- pintar -------------------------------------------------------------------------------
    def paintEvent(self, _):
        began = time.perf_counter()
        calm = self._front is not None and not self.moment
        p = QPainter(self)
        self._hints(p)
        try:
            if self.moment and not self.strip:
                self._live(p)
            elif self._alive():
                self._layers(p)
                self._start_calm()
            else:
                self.zones, self._still = [], False
                self._all(p)
                if self.moment:
                    self._strip_moment(p)
        except Exception:                               # noqa: BLE001 - un fallo al pintar no tumba nada
            log.exception("Panel: no se ha podido pintar")
            self._quiet()
        cost = (time.perf_counter() - began) * 1000
        if calm:
            self._calm_cost = .8 * self._calm_cost + .2 * cost
        else:
            self._cost = .7 * self._cost + .3 * cost

    @staticmethod
    def _hints(p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)

    def _all(self, p: QPainter, skip=()):
        self._skip, self._blocks, self._spots, self._numbers = skip, {}, {}, {}
        if self.strip:
            self._strip(p, self.width(), self.height())
        else:
            self._full(p, self.width(), self.height())

    def _live(self, p: QPainter):
        """Una imagen de la animación: la foto de lo que está quieto y, encima, lo que se mueve."""
        k = self.devicePixelRatioF()
        self._still = self._photo is not None
        if not self._still:
            self.zones = []
            pix = QPixmap(max(1, round(self.width() * k)), max(1, round(self.height() * k)))
            pix.setDevicePixelRatio(k)
            q = QPainter(pix)
            self._hints(q)
            try:
                self._all(q)                             # para saber qué trozos hay
                skip = self._playing()
                if skip:
                    self.zones = []
                    self._all(q, skip)
            finally:
                q.end()
            self._photo = pix
        p.drawPixmap(QPointF(0, 0), self._photo)
        for key in self._playing():
            self._blocks[key][1](p)
        self._over(p)
        self._still = False

    def _block(self, p, key, rect: QRectF, paint):
        """Un trozo que puede moverse solo. En la foto se deja en blanco si ahora le toca."""
        self._blocks[key] = (rect, paint)
        if key not in self._skip:
            paint(p)

    def _over(self, p: QPainter):
        """Lo que vuela por encima: bolas, estrellas, anillos."""
        m, spots = self.moment, self._spots
        if m.kind in ("derrota", "liga"):
            M.paint_banner(p, self.width(), self.height(), m.part("", self._ms), m.kind == "liga",
                           self.prize or "Enhorabuena, has llegado hasta el final" if m.kind == "liga"
                           else "Ha caído todo el equipo")
            return
        for who in m.who:
            t, spot = m.part(who, self._ms), spots.get(who)
            if m.kind == "pc" and M.PC in spots:
                start = m.starts.get(who)
                M.paint_store(p, start and start.center(), spots[M.PC], t, 15, self.width())
            elif m.kind == "medalla" and ("medalla", who) in spots:
                M.paint_medal(p, spots["medalla", who].center(), t)
            elif m.kind in ("vida", "gana") and "llama" in spots:
                M.paint_flame(p, spots["llama"].center(), t, m.kind == "gana")
            elif spot is None or not t:
                continue
            elif m.kind == "nivel":
                M.paint_level(p, spot, self._numbers.get(who, spot.center()), t, m.who[who][1] - m.who[who][0])
            elif m.kind == "evoluciona":
                M.paint_evolution(p, spot, t)
            elif m.kind == "captura":
                M.paint_capture(p, spot, t, min(17.0, spot.height() * .3))
            elif m.kind == "saca" and M.PC in spots:
                M.paint_withdraw(p, spots[M.PC].center(), spot, t, min(15.0, spot.height() * .3))
            elif m.kind == "revive":
                M.paint_revive(p, spot, t)
            elif m.kind == "cae":
                M.paint_fall(p, self._blocks[who][0], spot, t)

    def _full(self, p: QPainter, W: int, H: int):
        self.m = 20 if W >= 400 else 14
        inner, low = W - 2 * self.m, H < LOW
        if not (self._apart and self.design):
            p.fillRect(self.rect(), QColor(T.BG))
        if self.design:
            if not self._apart:
                self._backdrop(p)
        else:
            d.poly(p, [(W - 30, 0), (W, 0), (W, H), (W - 30 - H * T.CUT, H)], T.BG_CUT)
        y = self._header(p, W, low)
        top, h = y, 66 if low else 92
        self._block(p, M.LIVES, QRectF(self.m, top, inner, h), lambda p: self._lives(p, top, inner, low))
        y += h + (8 if low else 10)
        y = self._gyms_block(p, y, inner, low)
        bottom = self._foot(p, y, inner, H, low)
        self._team(p, y, inner, bottom - y)

    def _header(self, p, W, low) -> float:
        h, m, s = 48 if low else 58, self.m, self.run.s
        self._pane(p, QRectF(0, 0, W, h), T.SINK)
        pix = logo_pixmap(26)
        p.drawPixmap(QRectF(m, h / 2 - 13, 26, 26), pix, QRectF(pix.rect()))
        step = 28 if low and W < 400 else 34                            # exportar: si es alto, va abajo
        room = W - 2 * m - 38 - 4 - (3 + low) * step
        d.text(p, m + 38, h / 2 - 20, room, 22, s["nombre"] or short_name(s["juego"]["titulo"]),
               T.display_font(16))
        note, act = self._note() if low else ("", None)                 # sin sitio abajo
        said, good, tip = self._export if low else ("", True, "")
        if said:
            note, act = said, None
        x = m + 38
        if note:
            self._zone(QRectF(x, h / 2, room, 20), "aviso", act, tip or note)
        elif self.reading in ("directo", "guardado"):
            live = self.reading == "directo"
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T.LIVE if live else T.MUTED))
            p.drawEllipse(QRectF(x, h / 2 + 7, 7, 7))
            self._zone(QRectF(x - 4, h / 2, 16, 20), "lector", None, "Se actualiza mientras juegas"
                       if live else "Se actualiza cada vez que guardas en el juego")
            x, room = x + 13, room - 13
        d.text(p, x, h / 2 + 1, room, 18, note or f"{KINDS[s['tipo']]}, intento "
               f"{s['contadores']['intentos']['valor']}", T.text_font(13), T.LIVE if said and good else T.WARN if note else T.MUTED)
        undo = self.run.can_undo
        for i, (key, act, tip) in enumerate((
                *((("exportar", self._ask("exportar"), EXPORT_TIP),) if low else ()),
                ("deshacer", self.run.undo if undo else None,
                 f"Deshacer: {undo}" if undo else "Nada que deshacer"),
                ("plegar", self._ask("plegar"), "Plegar el panel a una tira"),
                ("menu", self._ask("menu"), "Opciones del panel y del locke"))):
            x = W - m - 20 - (2 + low - i) * step
            r = QRectF(x + 9 - step / 2, h / 2 - 17, step, 34)
            hot = self._zone(r, key, act, tip)
            if hot and act:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(T.SURFACE_2))
                p.drawRoundedRect(r, T.RADIUS, T.RADIUS)
            ink = T.TEXT if hot and act else T.MUTED
            if key == "deshacer":
                d.undo_icon(p, x, h / 2, (T.TEXT if undo else T.BORDER_STRONG))
            elif key == "exportar":
                d.icon(p, "copy", x, h / 2 - 9, 18, ink)
            elif key == "plegar":
                d.icon(p, f"chevron-{self.side}", x, h / 2 - 9, 18, ink)
            else:
                d.icon(p, "more", x, h / 2 - 9, 18, ink)
        return h + (10 if low else 14)

    # --- vidas
    def _lose(self):
        kind = "derrota" if self.run.s["vidas"]["modo"] == "derrota" else "vida"
        return self._do(kind) if kind == "derrota" else self._do("vida", cambio=-1)

    def _lives(self, p, y, inner, low):
        m, h = self.m, 66 if low else 92
        v, was = self.run.s["vidas"], self._waiting(M.LIVES, "vida", "gana")
        n = self.run.lives
        moving = self.moment and self.moment.who.get(M.LIVES)
        if was is not None and not moving:
            n = was                                        # aún no le toca: como estaba
        elif moving:
            n = moving[1]                                  # y si hay otro cambio esperando, también
        total = max(v["total"], n)
        t = self._at("vida", M.LIVES)
        lose_tip = "Derrota completa: pierdes una vida" if v["modo"] == "derrota" else "Perder una vida"
        over = self._zone(QRectF(m, y, inner, h), M.LIVES)
        d.poly(p, slab(m, y, inner, h), self._solid(T.SURFACE))
        if n == 0 and t >= .55:
            self._game_over(p, y, inner, h)
            return
        if n == 1 and total > 1 and not (moving and moving[0] < moving[1]):
            if t >= 1:
                self._last_life(p, y, inner, h, 1, over, lose_tip)
                return
        shown = n if was is None else was
        digits = len(str(shown))
        size = (40 if low else 52) - max(0, digits - 2) * (8 if low else 11)
        f = T.display_font(size)
        x = m + 16 + d.width(str(shown), f) + 14
        self._life_number(p, m + 16, y, h, str(shown), f, t)
        head = y + (7 if low else 13)
        d.text(p, x, head, 200, 20, "vida" if shown == 1 else "vidas", T.text_font(14, 600), T.MUTED)

        def flames(p):
            p.save()
            if self.design:                                # que nada pise la imagen fuera del corte
                shape = QPainterPath()
                shape.addPolygon(slab(m, y, inner, h))
                p.setClipPath(shape, Qt.IntersectClip)
            self._flames(p, x, head + 23, m + inner, y + h - 5, n, total, moving, lose_tip)
            p.restore()
        if self._apart:                                    # sus zonas se apuntan ya, con las demás
            nowhere = QPixmap(1, 1)
            blank = QPainter(nowhere)
            flames(blank)
            blank.end()
            self._fires.append((QRectF(x - 8, head + 14, self._flames_end - x + 16, y + h - head - 14), flames))
        else:
            flames(p)
        self._plus_minus(p, m + inner - (h * T.CUT * .35 + 66), head - 4, lose_tip, 28, 23)
        if n == 1 and total > 1 and t < 1 and not (moving and moving[0] < moving[1]):
            self._last_life(p, y, inner, h, M.seg(t, .55, 1), False, lose_tip)

    def _life_number(self, p, x, y, h, value, f, t):
        w, won = d.width(value, f), self._at("gana", M.LIVES)
        p.save()
        p.translate(x + w / 2, y + h / 2)
        color, size = T.TEXT, 1.0
        if 0 < t < 1:
            hit = M.seg(t, M.TURN["vida"], .85)
            p.translate(5 * math.sin(hit * 30) * (1 - hit) if hit else 0, 0)
            color = T.mix(T.DANGER, T.TEXT, M.seg(t, .55, 1)) if hit else T.TEXT
            size = 1 + .22 * M.bump(M.seg(hit, 0, .4))
        elif 0 < won < 1:
            hit = M.seg(won, M.TURN["gana"], .9)
            size, color = 1 + .35 * M.bump(M.seg(hit, 0, .6)), T.mix(T.LIVE, T.TEXT, hit) if hit else T.TEXT
        p.scale(size, size)
        d.text(p, -w / 2, -h / 2, w + 4, h, value, f, color)
        p.restore()

    def _flames(self, p, x, y, right, bottom, n, total, moving, lose_tip):
        """Una llama por vida. Caben hasta unas treinta en dos filas; el resto se sale por el borde."""
        room, high = right - x - (bottom - y) * T.CUT - 12, bottom - y - 4
        k, rows = min(38.0, high), 1
        while k > 9 and total > rows * int(room // (d.flame_w(k) + 3)) and total <= LIVES_SHOWN:
            k -= 1
            rows = 2 if k * 2 + 4 <= high else 1
        off = total > rows * int(room // (d.flame_w(k) + 3)) or total > LIVES_SHOWN
        if off:
            k, rows = min(24.0, (high - 4) / 2), 2
        fw = d.flame_w(k)
        cols = -(-total // rows)
        step = fw + 4 if off else min(fw + 13, room / cols)
        y += (high - rows * k - (rows - 1) * 4) / 2
        self._flames_end = min(right, x + cols * step)
        old, new = moving or (n, n)
        lost, won = self._at("vida", M.LIVES), self._at("gana", M.LIVES)
        p.save()
        if off:                                              # se van por debajo del corte
            c = 92 * T.CUT
            p.setClipRect(QRectF(x - 20, y - 60, right - x + 20 - c * .35, 160), Qt.IntersectClip)
        for i in range(min(total, rows * (int((right - x) / step) + 1))):
            fx, fy = x + (i // rows) * step, y + (i % rows) * (k + 4)
            hot = False
            if rows == 1 and not off:
                hot = self._zone(QRectF(fx - (step - fw) / 2, fy - 4, step, k + 8), f"llama{i}",
                                 self._lose() if i < n else self._do("vida", cambio=1),
                                 lose_tip if i < n else "Recuperar una vida")
            changing = min(old, new) <= i < max(old, new)
            t = lost if new < old else won
            if changing and i == min(old, new):
                self._spots["llama"] = QRectF(fx, fy, fw, k)
            color = T.mix(T.LIVE, T.TEXT, .35) if hot else T.LIVE
            if not (changing and t < 1):
                self._flame(p, fx, fy, k, i < n, color, self._solid(T.SURFACE), n=i)
                continue
            d.flame(p, fx, fy, k, False, back=self._solid(T.SURFACE))
            if new < old:                                    # da un último fogonazo y se apaga
                size = 1 + .35 * M.bump(M.seg(t, 0, .3)) if t < .3 else 1 - M.seg(t, .3, .62)
            else:
                size = max(0.0, M.back(M.seg(t, .2, .55)))
            if size > .02:
                self._flame(p, fx, fy, k, True, T.mix(T.LIVE, T.TEXT, M.bump(M.seg(t, .05, .45)) * .8), scale=size, n=i)
        if off:                                              # y se difuminan antes de salir
            edge = right - 92 * T.CUT * .35
            fade = QLinearGradient(edge - 70, 0, edge, 0)
            clear = QColor(self._solid(T.SURFACE))
            clear.setAlpha(0)
            fade.setColorAt(0, clear)
            fade.setColorAt(1, QColor(self._solid(T.SURFACE)))
            p.fillRect(QRectF(edge - 70, y - 3, 70, rows * (k + 4) + 6), fade)
        p.restore()

    def _plus_minus(self, p, x, y, lose_tip, w=34, h=34):
        full = self.run.lives >= self.run.s["vidas"]["total"]
        for i, (key, label, act, tip) in enumerate((
                ("menosvida", "−", self._lose(), lose_tip),
                ("masvida", "+", self._do("vida", cambio=1), "Añadir una vida" if full else "Recuperar una vida"))):
            r = QRectF(x + i * (w + 6), y, w, h)
            d.button(p, r, label, hover=self._zone(r, key, act, tip))

    def _last_life(self, p, y, inner, h, t, over, lose_tip):
        """La última se nota: el bloque entero se enciende."""
        m, total = self.m, self.run.s["vidas"]["total"]
        cut = h * T.CUT
        p.save()
        if t < 1:                                 # entra en diagonal, de izquierda a derecha
            edge = m + (inner + cut) * t
            p.setClipRect(QRectF(m, y, max(0.0, edge - m), h))
        d.poly(p, slab(m, y, inner, h), T.LIVE)
        def fire(p):
            self._flame(p, m + 20, y + 12, h - 24, True, T.ON_ACCENT)
        if self._apart:
            self._fires.append((QRectF(m + 8, y + 2, d.flame_w(h - 24) + 24, h - 4), fire))
        else:
            fire(p)
        x = m + 20 + d.flame_w(h - 24) + 16
        room = inner - (x - m) - cut - (86 if over else 6)
        d.text(p, x, y + h / 2 - 25, room, 30, "Última vida",
               T.display_font(24 if inner >= 360 else 20), T.ON_ACCENT)
        d.text(p, x, y + h / 2 + 5, room, 20, f"Has perdido {total - 1} de {total}",
               T.text_font(14, 600), T.ON_ACCENT)
        p.restore()
        if over:
            self._plus_minus(p, m + inner - cut - 82, y + h / 2 - 17, lose_tip)

    def _game_over(self, p, y, inner, h):
        m, w = self.m, 122
        room = inner - 16 - w - h * T.CUT - 16
        d.text(p, m + 16, y + h / 2 - 25, room, 30, "Sin vidas", T.display_font(22 if inner >= 360 else 17))
        r = QRectF(m + 14, y + h / 2 + 4, min(room, 130), 24)
        hot = self._zone(r, "masvida", self._do("vida", cambio=1), "Vuelve a tener una vida")
        d.text(p, m + 16, y + h / 2 + 5, room, 20, "Recuperar una", T.text_font(14, 600),
               T.TEXT if hot else T.MUTED)
        b = QRectF(m + inner - h * T.CUT - w - 6, y + h / 2 - 18, w, 36)
        d.button(p, b, "Nuevo intento", "primary",
                 self._zone(b, "reintentar", self._ask("reintentar"),
                            "Empieza otra partida de locke con las mismas reglas. Esta se guarda"))

    # --- límite y gimnasios
    def _gyms_block(self, p, y, inner, low) -> float:
        if not self.run.s["gimnasios"]:
            return y
        rows = -(-len(self.run.medals) // 8)
        h = (74 if low else 88) + (0 if low or not rows else 42 * rows + (6 if rows > 1 else 0))
        self._block(p, "gimnasios", QRectF(self.m, y, inner, h), lambda p: self._gyms(p, y, h, inner, low))
        return y + h + (8 if low else 10)

    def _gyms(self, p, y, h, inner, low):
        m, run = self.m, self.run
        medals = run.medals
        rows = [medals[i:i + 8] for i in range(0, len(medals), 8)]
        nxt, cap = run.next_gym(), run.cap
        top = 74 if low else 88
        self._pane(p, QRectF(m, y, inner, h), T.SURFACE)
        bw = 108 if inner >= 360 else 92
        d.poly(p, slab(m, y, bw + top * T.CUT * .5, top), self._solid(T.SURFACE_3, .5))
        box = QRectF(m, y, bw, top)
        hot = self._zone(box, "limite", None, "Nivel más alto permitido hasta el siguiente gimnasio"
                         if cap else "Sin límite de nivel")
        d.text(p, m + 14, y + 8, bw, 18, "Límite", T.text_font(13, 600), T.MUTED)
        if hot and cap:
            d.text(p, m + 14, y + 24, bw, 20, str(cap), T.display_font(18))
            for i, (label, n) in enumerate((("−", -1), ("+", 1))):
                r = QRectF(m + 12 + i * 36, y + top - 34, 32, 28)
                d.button(p, r, label, hover=self._zone(
                    r, "limite" + label, self._do("limite", cambio=n),
                    "Solo hasta el siguiente gimnasio"))
        else:
            d.text(p, m + 14, y + 24, bw - 14, top - 32, str(cap) if cap else "—",
                   T.display_font(38 if low else 44))
        x = m + bw + 28
        room = inner - bw - 36
        if nxt:
            i, g = nxt
            liga = g["tipo"] == "liga"
            over = self._zone(QRectF(x - 6, y, inner - bw - 22, top), "siguiente",
                              self._do("medalla", gimnasio=i),
                              "Marcar como superada" if liga else "Marcar como conseguida")
            head = "Último paso" if liga else games.step_name(i, g["tipo"])
            title = g["nombre"] or f"Gimnasio {i + 1}"
            if low and rows:                             # el nombre y, debajo, sus medallas
                d.text(p, x, y + 9, room, 24, title, T.display_font(17), T.ACCENT_TEXT if over else T.TEXT)
                self._few_medals(p, x - 6, y + 52, inner - bw - 30, rows, i)
                return
            d.text(p, x, y + top / 2 - 31, room, 18, head if g["nombre"] else "Siguiente",
                   T.text_font(13, 600), T.MUTED)
            d.text(p, x, y + top / 2 - 14, room, 24, title, T.display_font(17))
            if over:
                r = QRectF(x, y + top / 2 + 11, min(room, 112), 26)
                d.button(p, r, "Superada" if liga else "Conseguida", hover=True)
            else:
                d.text(p, x, y + top / 2 + 10, room, 20, g["lugar"], T.text_font(13), T.MUTED)
        elif low and rows:
            d.text(p, x, y + 9, room, 24, "Todo superado", T.display_font(17))
            self._few_medals(p, x - 6, y + 52, inner - bw - 30, rows, -1)
        else:
            d.text(p, x, y + top / 2 - 25, room, 24, "Todo superado", T.display_font(17))
            d.text(p, x, y + top / 2 + 1, room, 20, "Enhorabuena", T.text_font(13), T.MUTED)
        if not low:
            my = y + top + 20
            for row in rows:
                step = (inner - 24) / 8
                for j, (i, g) in enumerate(row):
                    self._medal(p, m + 12 + step * (j + .5), my, i, g, bool(nxt) and nxt[0] == i, step)
                my += 44

    def _few_medals(self, p, x, cy, room, rows, nxt):
        """Con poca altura, una sola fila: la de la siguiente medalla."""
        row = next((r for r in rows if any(i == nxt for i, _ in r)), rows[-1])
        step = room / 8
        for j, (i, g) in enumerate(row):
            self._medal(p, x + step * (j + .5), cy, i, g, i == nxt, step, min(10.5, step * .4))

    def _medal(self, p, cx, cy, i, g, is_next, step, size=13.5):
        on = g["conseguido"]["valor"]
        name = g["nombre"] or games.step_name(i, g["tipo"])
        cap = f", límite {g['limite']}" if g["limite"] else ""
        hot = self._zone(QRectF(cx - step / 2, cy - 18, step, 36), f"medalla{i}",
                         self._do("medalla", gimnasio=i, conseguida=not on),
                         f"{name}{cap}. {'Quitar' if on else 'Marcar como conseguida'}")
        self._spots["medalla", i] = QRectF(cx - 14, cy - 14, 28, 28)
        t, turn = self._at("medalla", i) if on else 1.0, M.TURN["medalla"]
        r = size + (1.5 if hot else 0)
        image = self._image(g["imagen"])
        if t >= 1:
            d.medal(p, cx, cy, r, i, "si" if on else "sig" if is_next else "no", image)
            return
        if t < turn:                             # el hueco que la espera
            d.medal(p, cx, cy, r, i, "no" if image is None else "sig", image)
        if t > 0:                                # cae de lejos girando, y al llegar rebota
            fall = M.seg(t, .06, turn)
            grow = 1 + 3.6 * (1 - fall) ** 2 if t < turn else 1 + .45 * M.bump(M.seg(t, turn, turn + .25))
            p.save()
            p.setOpacity(min(1.0, fall * 2.5))
            p.translate(cx, cy - 34 * (1 - fall) ** 2)
            p.rotate(-200 * (1 - fall) ** 2)
            d.medal(p, 0, 0, r * grow, i, "si", image)
            p.restore()

    def _image(self, name: str) -> QPixmap | None:
        """Imagen propia de una medalla; si no se puede leer, se dibuja la de siempre."""
        if not name:
            return None
        if name not in self._images:
            pix = QPixmap(str(store.medal_path(self.run.s["juego"]["id"], name)))
            self._images[name] = None if pix.isNull() else pix
        return self._images[name]

    # --- equipo
    def _team(self, p, y, inner, avail):
        team, gap = self.run.s["equipo"], 4
        if avail / TEAM_MAX - gap >= ROW_MIN - 4:
            rh = min(ROW_MAX, avail / TEAM_MAX - gap)
            for i in range(TEAM_MAX):
                self._place(p, self._row, y, inner, rh, team[i] if i < len(team) else None, i)
                y += rh + gap
            return
        cw, ch = (inner - 8) / 2, max(20.0, avail / 3 - 6)
        for i in range(TEAM_MAX):
            self._place(p, self._cell, self.m + (i % 2) * (cw + 8), y + (i // 2) * (ch + 6), cw, ch,
                        team[i] if i < len(team) else None, i)

    def _place(self, p, paint, *where):
        *_, m, i = where
        if paint == self._row:
            y, inner, h, _, _ = where
            box = QRectF(self.m, y, inner, h)
        else:
            box = QRectF(*where[:4])
        if m is None:
            paint(p, *where)
            return
        self._block(p, m["id"], box, lambda p: self._arriving(p, box, m, lambda: paint(p, *where)))

    def _arriving(self, p, box: QRectF, m, paint):
        """Un Pokémon recién llegado: primero el hueco y, cuando se abre la bola, se va llenando."""
        t, kind = next(((x, k) for k in ("captura", "saca") if (x := self._at(k, m["id"])) < 1), (1.0, ""))
        if t >= 1:
            shake = self._at("duda", m["id"])
            p.save()
            if 0 < shake < 1:
                p.translate(7 * math.sin(shake * 38) * (1 - shake), 0)
            paint()
            if 0 < shake < 1:
                p.setOpacity(M.bump(shake))
                d.poly(p, slab(box.x(), box.y(), box.width(), box.height()), None, T.DANGER, 2)
            p.restore()
            return
        shape = slab(box.x(), box.y(), box.width(), box.height())
        d.poly(p, shape, None, T.BORDER, 1.4)
        self._spots[m["id"]] = self._spot_in(box)
        turn = M.TURN[kind]
        if t < turn:
            return
        fill, c = M.seg(t, turn, .94), box.height() * T.CUT
        edge = box.x() + (box.width() + c + 6) * (1 - (1 - fill) ** 1.6)
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(box.x() - 2, box.y() - 2), QPointF(edge, box.y() - 2),
                                   QPointF(edge - c, box.bottom() + 2), QPointF(box.x() - 2, box.bottom() + 2)]))
        p.save()
        p.setClipPath(path)
        paint()
        p.restore()
        if fill < 1:                             # el filo de luz que lo va dibujando
            band = QPolygonF([QPointF(edge - 5, box.y()), QPointF(edge, box.y()),
                              QPointF(edge - c, box.bottom()), QPointF(edge - c - 5, box.bottom())])
            d.poly(p, band.intersected(shape), T.LIVE)

    def _spot_in(self, box: QRectF) -> QRectF:
        """Dónde va la imagen del Pokémon dentro de su sitio."""
        row = box.width() > self.width() * .6
        s = min(box.height() - 8, (74 if box.width() >= 380 else 60) if row else min(60, box.width() * .3))
        return QRectF(box.x() + (12 if row else 6), box.y() + (box.height() - s) / 2, s, s)

    def _face(self, p, m, box: QRectF, state: str):
        """La imagen del Pokémon, con lo que le esté pasando."""
        mid, spot = m["id"], self._spot_in(box)
        self._spots[mid] = spot
        c, s = spot.center(), spot.width()
        before = self._waiting(mid, "evoluciona")
        dex, light, size, dx, dy, turn = m["especie"]["valor"], 0.0, 1.0, 0.0, 0.0, 0.0
        if before:
            dex = before[0]
        evo, level, fall = self._at("evoluciona", mid), self._at("nivel", mid), self._at("cae", mid)
        born = min(self._at("captura", mid), self._at("saca", mid) if self._at("saca", mid) < 1 else 1.0)
        if 0 < evo < 1:
            half = M.TURN["evoluciona"]
            if evo < half:                           # silueta de luz que duda entre las dos formas
                u = M.seg(evo, .12, half)
                light = M.seg(evo, .02, .16)
                if u > .25 and math.sin(u * u * 46) > 0:
                    dex = m["especie"]["valor"]
                size = 1 + .10 * math.sin(u * u * 46) + .12 * u
            else:
                light, size = 1 - M.seg(evo, half + .04, half + .2), .4 + .6 * M.back(M.seg(evo, half, half + .2))
        elif M.TURN["nivel"] < level < 1:            # dos saltitos de alegría
            u = M.seg(level, M.TURN["nivel"], .92)
            dy = -s * (.24 if u < .55 else .12) * abs(math.sin(math.pi * u / .55))
            light = .55 * (1 - M.seg(level, M.TURN["nivel"], .5))
        elif born < 1:
            turn_at = M.TURN["captura" if self._at("captura", mid) < 1 else "saca"]
            u = M.seg(born, turn_at, turn_at + .2)
            size, light = max(.02, M.back(u)), 1 - M.seg(born, turn_at + .06, turn_at + .3)
        elif 0 < fall < 1:                           # el golpe lo sacude y cae
            hit = M.seg(fall, .16, .5)
            dx = 7 * math.sin(hit * 40) * (1 - hit) if hit else 0
            drop = M.seg(fall, .4, .62)
            turn, dy = 14 * M.bump(drop), 6 * M.bump(drop)
        p.save()
        p.translate(c.x() + dx, c.y() + dy)
        p.rotate(turn)
        p.scale(size, size)
        d.sprite(p, -s / 2, -s / 2, s, dex, m["variocolor"], self._called(m), state, light)
        p.restore()

    def _called(self, m) -> str:
        before = self._waiting(m["id"], "evoluciona")
        return before[1] if before else name_of(m)

    def _level(self, m) -> int:
        """El nivel que toca enseñar: el de antes hasta que salta, o contando si acaba de llegar."""
        was, lv = self._waiting(m["id"], "nivel"), m["nivel"]["valor"]
        born = self._at("captura", m["id"])
        if born < 1:
            return max(1, round(lv * M.out(M.seg(born, .62, .92))))
        return lv if was is None else was

    def _number(self, p, m, x, y, w, h, value: str, f, color, align):
        """El nivel. Al subir, da un bote y se queda un momento dorado."""
        tw, t = d.width(value, f), self._at("nivel", m["id"])
        cx = x + w - tw / 2 if align == d.RIGHT else x + tw / 2 if align == d.LEFT else x + w / 2
        self._numbers[m["id"]] = QPointF(cx, y + h / 2)
        if not M.TURN["nivel"] < t < 1:
            d.text(p, x, y, w, h, value, f, color, align)
            return
        u = M.seg(t, M.TURN["nivel"], .75)
        size = 1 + .75 * (1 - u) * abs(math.cos(u * 7))
        p.save()
        p.translate(cx, y + h / 2)
        p.scale(size, size)
        d.text(p, -w / 2, -h / 2, w, h, value, f, T.mix(T.LIVE, color, M.seg(t, .8, 1)), Qt.AlignCenter)
        p.restore()

    def _rising(self, p, mid, x, y, w, h):
        """Sube de nivel: una barra se llena, y un barrido de luz cruza la fila."""
        t = self._at("nivel", mid)
        if not 0 < t < 1:
            return
        shape, turn = slab(x, y, w, h), M.TURN["nivel"]
        c, full = h * T.CUT, M.out(M.seg(t, .03, turn))
        p.save()
        p.setOpacity(1 - M.seg(t, .7, 1))
        d.poly(p, QPolygonF([QPointF(x, y + h - 4), QPointF(x + w * full, y + h - 4),
                             QPointF(x + w * full, y + h), QPointF(x, y + h)]).intersected(shape), T.LIVE)
        u = M.seg(t, turn, turn + .34)
        if 0 < u < 1:
            edge = x + (w + c + 90) * u - 70
            for wide, a in ((70, .16), (34, .24)):
                p.setOpacity(a)
                d.poly(p, QPolygonF([QPointF(edge + c, y), QPointF(edge + c + wide, y), QPointF(edge + wide, y + h),
                                     QPointF(edge, y + h)]).intersected(shape), T.LIVE)
        p.restore()

    def _free(self, p, x, y, w, h, i):
        first = i == len(self.run.s["equipo"])
        hot = self._zone(QRectF(x, y, w, h), f"hueco{i}", self._ask("anadir"), "Añadir un Pokémon")
        self._pane(p, slab(x, y, w, h), T.SURFACE if hot else "", T.BORDER_STRONG if hot else T.BORDER)
        d.text(p, x + 18, y, w - 30, h, "Añadir Pokémon" if hot or first else "Hueco libre",
               T.text_font(14, 600 if hot or first else 400),
               T.TEXT if hot else T.MUTED if first else self._faint())

    def _plate(self, p, x, y, w, h, m, hot) -> bool:
        """El fondo de un Pokémon. Devuelve si ya se le pinta como caído."""
        fallen = m["estado"]["valor"] == FALLEN
        t = self._at("cae", m["id"]) if fallen else 1.0
        if fallen and t >= 1:
            self._pane(p, slab(x, y, w, h), T.SINK if hot else "", T.BORDER)
            return True
        self._pane(p, slab(x, y, w, h), T.SURFACE_2 if hot else T.SURFACE)
        self._rising(p, m["id"], x, y, w, h)
        if fallen:                       # un tajo rosa cruza la fila y se lo lleva
            p.save()
            shape = slab(x, y, w, h)
            c, edge = h * T.CUT, x + (w + 90) * M.seg(t, .12, .62) - 60
            p.setClipRect(QRectF(x, y, w, h))
            band = QPolygonF([QPointF(edge + c, y), QPointF(edge + c + 26, y),
                              QPointF(edge + 26, y + h), QPointF(edge, y + h)])
            if t > .12:
                d.poly(p, band.intersected(shape), T.DANGER)
            p.restore()
            return t > .4
        return False

    def _status(self, p, m, x, cy, w, fallen, extra: str = ""):
        """Segunda línea: debilitado, caído o la especie."""
        f = T.text_font(14, 600)
        if fallen:
            d.cross(p, x + 2, cy - 4, 8)
            d.text(p, x + 17, cy - 10, w - 17, 20, "Caído", f, T.DANGER)
        elif m["estado"]["valor"] == FAINTED:
            p.setPen(d.pen(T.MUTED, 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x + 6, cy), 4.5, 4.5)
            d.text(p, x + 17, cy - 10, w - 17, 20, "Debilitado", f, T.MUTED)
        elif extra:
            d.text(p, x, cy - 10, w, 20, extra, T.text_font(14), T.MUTED)

    def _name(self, p, m, x, y, w, h, px, fallen):
        f = T.text_font(px, 700)
        name, evo = self._called(m), self._at("evoluciona", m["id"])
        ink = T.mix(T.LIVE, T.TEXT, M.seg(evo, .82, 1)) if M.TURN["evoluciona"] <= evo < 1 else T.TEXT
        d.text(p, x, y, w, h, name, f, self._faint() if fallen else ink)
        if fallen:
            p.setPen(d.pen(self._faint(), 2))
            p.drawLine(QPointF(x - 2, y + h / 2 + 1), QPointF(x + min(w, d.width(name, f)) + 2, y + h / 2 + 1))

    def _row(self, p, y, inner, rh, m, i):
        x0 = self.m
        if m is None:
            self._free(p, x0, y, inner, rh, i)
            return
        mid, wide = m["id"], inner >= 380
        hot = self._zone(QRectF(x0, y, inner, rh), f"pokemon{i}", self._ask("pokemon", mid),
                         "Editar, mandar al PC o quitar")
        fallen = self._plate(p, x0, y, inner, rh, m, hot)
        doubt = mid in self.run.s["dudas"]
        lv, before = self._level(m), self._waiting(mid, "evoluciona")
        dex = before[0] if before else m["especie"]["valor"]
        s = min(rh - 8, 74 if wide else 60)
        self._face(p, m, QRectF(x0, y, inner, rh),
                   FALLEN if fallen else FAINTED if m["estado"]["valor"] == FAINTED else ALIVE)
        x = x0 + 12 + s + 14
        right = x0 + inner - rh * T.CUT - 12
        cy = y + rh / 2
        species = games.species_name(dex)
        species = "" if species == self._called(m) else species
        two = bool(species) or fallen or doubt or m["estado"]["valor"] != "vivo"

        roomy = right - x >= 290
        if doubt and not roomy:
            self._question(p, i, m, x, cy, right - x, 17, min(28.0, rh / 2 - 3))
            return
        if doubt:
            yes, no, wy, wn = "Ha caído", "Sigue en pie", 84, 104
            r2 = QRectF(right - wn, cy - 17, wn, 34)
            r1 = QRectF(r2.x() - wy - 8, cy - 17, wy, 34)
            d.button(p, r1, yes, "danger", self._zone(r1, f"si{i}", self._do("cae", pokemon=mid),
                                                      "Pasa al cementerio"))
            d.button(p, r2, no, hover=self._zone(r2, f"no{i}", self._do("sigue", pokemon=mid),
                                                 "Se queda como debilitado"))
            edge = r1.x()
        elif hot and fallen:
            r = QRectF(right - 74, cy - 17, 74, 34)
            d.button(p, r, "Quitar", hover=self._zone(r, f"quitar{i}", self._do("quita", pokemon=mid),
                                                      "Deja libre el hueco. Sigue en el cementerio"))
            edge = r.x()
        elif hot and not wide:                       # estrecho: el nombre arriba y los botones debajo
            self._name(p, m, x, cy - 24, right - x, 22, 17, False)
            self._quick(p, i, m, x, cy + 1, 30, min(28.0, rh / 2 - 3))
            return
        elif hot:
            w = 78 if roomy else 34
            r = QRectF(right - w, cy - 17, w, 34)
            d.button(p, r, "Caído" if roomy else "✕", "danger",
                     self._zone(r, f"caido{i}", self._do("cae", pokemon=mid), "Ha caído: al cementerio"))
            bx = r.x() - 118
            for n, (label, step) in enumerate((("−", -1), ("+", 1))):
                b = QRectF(bx + n * 74, cy - 17, 34, 34)
                d.button(p, b, label, hover=self._zone(
                    b, f"nivel{label}{i}", self._do("datos", pokemon=mid, nivel=lv + step),
                    "Bajar un nivel" if step < 0 else "Subir un nivel"))
            self._number(p, m, bx + 34, y, 40, rh, str(lv), T.display_font(20), T.TEXT, Qt.AlignCenter)
            edge = bx
        else:
            over = self.run.over_cap(m)
            f = T.display_font(22)
            self._number(p, m, right - 70, y, 70, rh, str(lv), f,
                         T.WARN if over else self._faint() if fallen else T.TEXT, d.RIGHT)
            edge = right - d.width(str(lv), f)
            if over:
                d.warn(p, edge - 26, cy - 9, 18)
                self._zone(QRectF(edge - 30, y, right - edge + 34, rh), f"pokemon{i}",
                           self._ask("pokemon", mid), f"Pasa del límite, que es {self.run.cap}")
            else:
                d.text(p, edge - 50, y + 2, 43, rh, "Nv.", T.text_font(13), self._faint(), d.RIGHT)
            edge -= 30
        room = edge - x - 8
        self._name(p, m, x, cy - 22 if two else y, room, 22 if two else rh, 17, fallen)
        if doubt:
            d.text(p, x, cy + 2, room, 20, "¿Ha caído?", T.text_font(14, 600), T.TEXT)
        elif two:
            self._status(p, m, x, cy + 12, room, fallen, species)

    def _cell(self, p, x0, y0, cw, ch, m, i):
        if m is None:
            self._free(p, x0, y0, cw, ch, i)
            return
        mid = m["id"]
        hot = self._zone(QRectF(x0, y0, cw, ch), f"pokemon{i}", self._ask("pokemon", mid),
                         "Editar, mandar al PC o quitar")
        fallen = self._plate(p, x0, y0, cw, ch, m, hot)
        doubt, lv = mid in self.run.s["dudas"], self._level(m)
        s = min(ch - 8, 60, cw * .3)
        self._face(p, m, QRectF(x0, y0, cw, ch),
                   FALLEN if fallen else FAINTED if m["estado"]["valor"] == FAINTED else ALIVE)
        x, cy = x0 + s + 14, y0 + ch / 2
        room = cw - s - 14 - ch * T.CUT * .5 - 6
        bh = min(24.0, ch / 2 - 2)
        by = cy + 1
        if doubt:
            self._question(p, i, m, x, cy, room, 15, bh)
            return
        self._name(p, m, x, cy - 21, room, 20, 15, fallen)
        if hot and fallen:
            r = QRectF(x, by, min(room, 70), bh)
            d.button(p, r, "Quitar", hover=self._zone(r, f"quitar{i}", self._do("quita", pokemon=mid),
                                                      "Deja libre el hueco. Sigue en el cementerio"), px=13)
        elif hot:
            self._quick(p, i, m, x, by, min(28.0, (room - 12) / 4), bh)
        elif fallen or m["estado"]["valor"] == FAINTED:
            self._status(p, m, x, cy + 11, room, fallen)
        else:
            over = self.run.over_cap(m)
            if over:
                d.warn(p, x, cy + 4, 14)
            self._number(p, m, x + (19 if over else 0), cy + 1, room - 19, 20, f"Nv. {lv}",
                         T.text_font(14, 600), T.WARN if over else T.MUTED, d.LEFT)

    def _question(self, p, i, m, x, cy, room, px, bh):
        """«¿Ha caído?» con poco sitio: la pregunta arriba y las respuestas debajo."""
        name = name_of(m)
        ask = f"¿Ha caído {name}?" if room >= 150 else f"¿Cayó {name}?" if room >= 95 else f"¿{name}?"
        d.text(p, x, cy - 22, room, 20, ask, T.text_font(px, 700))
        w = min(64.0, room / 2 - 3)
        long = room >= 200
        for key, label, kind, act, tip, w in (
                ("si", "Ha caído" if long else "Sí", "danger", "cae", "Pasa al cementerio", 84 if long else w),
                ("no", "Sigue en pie" if long else "No", "", "sigue", "Se queda como debilitado",
                 104 if long else w)):
            r = QRectF(x, cy + 1, w, bh)
            x += w + 6
            d.button(p, r, label, kind, self._zone(r, f"{key}{i}", self._do(act, pokemon=m["id"]), tip), 13)

    def _quick(self, p, i, m, x, y, bw, bh):
        """Nivel y caído en pequeño."""
        mid, lv = m["id"], self._level(m)
        for n, (label, step) in enumerate((("−", -1), ("+", 1))):
            r = QRectF(x + n * bw * 2, y, bw, bh)
            d.button(p, r, label, hover=self._zone(
                r, f"nivel{label}{i}", self._do("datos", pokemon=mid, nivel=lv + step),
                "Bajar un nivel" if step < 0 else "Subir un nivel"))
        self._number(p, m, x + bw, y, bw, bh, str(lv), T.text_font(14, 700), T.TEXT, Qt.AlignCenter)
        r = QRectF(x + bw * 3 + 8, y, bw, bh)
        d.button(p, r, "✕", "danger",
                 self._zone(r, f"caido{i}", self._do("cae", pokemon=mid), "Ha caído: al cementerio"))

    # --- pie: lo último, cementerio y más
    def _foot(self, p, y0, inner, H, low) -> float:
        """Se pinta desde abajo. Devuelve dónde acaba el sitio del equipo."""
        m, s = self.m, self.run.s
        graves = s["cementerio"]
        shown = min(GRAVES_SHOWN, len(graves)) if self.graves_open else 0
        if low:
            shown = min(shown, 2)
        h = 44 + (10 + 30 * shown if shown else 0)
        y = H - 14 - h
        op, cut = self.graves_open and shown > 0, 44 * T.CUT
        # El PC, siempre en la esquina de abajo a la izquierda
        pw = 74 if inner >= 360 else 62
        self._block(p, M.PC, QRectF(m, y, pw, 44), lambda p, y=y: self._pc(p, y, pw))
        x0, rest = m + pw - cut + 6, inner - pw + cut - 6
        w1 = rest if op else max(158.0, rest * .56)
        hot = self._zone(QRectF(x0 + cut / 2, y, w1 - cut, 44), "cementerio", self._toggle_graves
                         if graves else None, "" if graves else "De momento, nadie")
        self._pane(p, slab(x0, y, w1, 44, left=True, right=not op), T.SURFACE if hot and graves else T.SINK)
        d.icon(p, "chevron-down" if op else "chevron-right", x0 + 17, y + 13)
        f = T.text_font(15, 600)
        d.text(p, x0 + 40, y, 200, 44, "Cementerio", f)
        d.text(p, x0 + 40 + d.width("Cementerio", f) + 7, y, 60, 44, str(len(graves)), T.text_font(15), T.MUTED)
        if op:
            self._pane(p, QRectF(m, y + 44, inner, h - 44), T.SINK)
            self._graves(p, y + 44, inner, graves, shown)
        else:
            x = x0 + w1 - cut + 6
            w = m + inner - x
            hot = self._zone(QRectF(x + cut / 2, y, w - cut / 2, 44), "mas", self._ask("mas"),
                             "Contadores, capturas por ruta, reglas y ruleta")
            self._pane(p, slab(x, y, w, 44, left=True, right=False), T.SURFACE if hot else T.SINK)
            d.text(p, x + 25, y, w - 28, 44, "Más", f)
            if w >= 160:
                d.text(p, x + 63, y, w - 72, 44, "rutas, reglas", T.text_font(14), T.MUTED)
        if not low and not op:
            y -= 40
            said, good, tip = self._export
            hot = self._zone(QRectF(m, y, inner, 32), "exportar", self._ask("exportar"), tip or EXPORT_TIP)
            d.button(p, QRectF(m, y, inner, 32), "", hover=hot)
            label, f = said or "Exportar equipo", T.text_font(14, 600)
            ink = T.TEXT if not said or label.endswith("…") else T.LIVE if good else T.WARN
            x = m + (inner - 26 - d.width(label, f)) / 2
            d.icon(p, "check" if said and ink == T.LIVE else "copy", x, y + 7, 18, ink)
            d.text(p, x + 26, y, inner, 31, label, f, ink)
            y -= 2
        last = s["ultimo"]["texto"] if s["ultimo"] else ""
        undo, (note, act) = self.run.can_undo, self._note()
        if low or op or not (undo or last or note):
            return y - 10
        y -= 34
        if self.design:
            self._pane(p, QRectF(0, y, self.width(), 24), T.BG)
        if note:
            d.warn(p, m, y + 4, 15)
            if act:
                self._zone(QRectF(m, y, inner, 24), "aviso", act, "Pulsa para elegir qué hacer")
            d.text(p, m + 22, y, inner - 22, 24, note, T.text_font(14, 600), T.WARN)
            return y - 6
        w = d.width("Deshacer", T.text_font(14, 600)) if undo else 0
        d.text(p, m, y, inner - w - 12, 24, undo or last, T.text_font(14), T.MUTED)
        if undo:
            r = QRectF(m + inner - w - 6, y, w + 6, 24)
            hot = self._zone(r, "deshacer2", self.run.undo, "")
            d.text(p, r.x(), y, w + 6, 24, "Deshacer", T.text_font(14, 600),
                   T.ACCENT_TEXT if hot else T.TEXT, d.RIGHT)
        return y - 6

    def _pc(self, p, y, w):
        """Los que están en el PC. Se enciende y da un bote cuando le llega uno."""
        m, n = self.m, len(self.run.s["reserva"])
        glow = hop = 0.0
        waiting = [q for q in (self.moment, *self._queue) if q and q.kind == "pc"]
        for q in waiting:
            for who in q.who:
                t = q.part(who, self._ms) if q is self.moment else 0.0
                if t < M.TURN["pc"]:
                    n -= 1
                else:
                    glow = max(glow, 1 - M.seg(t, .7, 1))
                    hop = max(hop, M.bump(M.seg(t, M.TURN["pc"], .74)))
        if self.moment and self.moment.kind == "saca":
            glow = max(glow, 1 - self.moment.part(next(iter(self.moment.who)), self._ms))
        box = QRectF(m, y, w, 44)
        self._spots[M.PC] = box
        hot = self._zone(box.adjusted(0, 0, -8, 0), "pc", self._ask("pc"),
                         f"En el PC: {len(self.run.s['reserva'])}")
        self._pane(p, slab(m, y, w, 44), T.SURFACE if hot else T.SINK)
        M.pc_icon(p, m + 11, y + 12 - 5 * hop, 24, glow)
        d.text(p, m + 42, y, w - 46, 44, str(max(0, n)), T.text_font(15, 600), T.mix(T.MUTED, T.LIVE, glow))

    def _toggle_graves(self):
        self.graves_open, self.graves_from = not self.graves_open, 0
        self.update()

    def _graves(self, p, y, inner, graves, shown):
        m = self.m
        self.graves_from = max(0, min(self.graves_from, len(graves) - shown))
        name_w = min(150, inner * .34)
        for i, g in enumerate(graves[self.graves_from:self.graves_from + shown]):
            hot = self._zone(QRectF(m, y, inner, 30), f"tumba{i}", self._ask("tumba", g["id"]),
                             "Apuntar dónde cayó, o recuperarlo")
            if hot:
                p.fillRect(QRectF(m, y, inner, 30), QColor(T.SURFACE))
            d.cross(p, m + 16, y + 11, 7, w=2)
            d.text(p, m + 36, y, name_w, 28, name_of(g), T.text_font(14, 600))
            d.text(p, m + 44 + name_w, y, 54, 28, f"Nv. {g['nivel']['valor']}", T.text_font(14), T.MUTED)
            x = m + 102 + name_w
            d.text(p, x, y, m + inner - x - 16, 28, g["donde"] or "¿Dónde?", T.text_font(14),
                   T.MUTED if g["donde"] else self._faint())
            y += 30
        if len(graves) > shown:                             # por dónde va, de todos los que hay
            x, top, h = m + inner - 6, y - 30 * shown, 30 * shown
            p.fillRect(QRectF(x, top, 3, h), QColor(T.SURFACE_2))
            p.fillRect(QRectF(x, top + h * self.graves_from / len(graves), 3, h * shown / len(graves)),
                       QColor(T.BORDER_STRONG))

    # --- plegado
    def _strip(self, p, W, H):
        run, s = self.run, self.run.s
        p.fillRect(self.rect(), QColor(T.BG))
        back = T.BG
        if self.design:
            self._backdrop(p)
            back = self._solid(T.BG)
            self._pane(p, QRectF(self.rect()), T.BG if self._style else "")
        self._pane(p, QRectF(0, 0, W, 58), T.SINK)
        hot = self._zone(QRectF(self.rect()), "desplegar", self._ask("plegar"), "Desplegar el panel")
        d.icon(p, "chevron-left" if self.side == "right" else "chevron-right", W / 2 - 9, 20, 18,
               T.TEXT if hot else T.MUTED)
        n, total = run.lives, s["vidas"]["total"]
        y = 74.0
        if total <= 6 and H >= 620:
            for i in range(total):
                d.flame(p, W / 2 - d.flame_w(30) / 2, y, 30, i < n, back=back)
                y += 40
        else:
            d.flame(p, W / 2 - d.flame_w(30) / 2, y, 30, n > 0, back=back)
            d.text(p, 0, y + 32, W, 26, str(n), T.display_font(18), T.TEXT, Qt.AlignCenter)
            y += 62
        if run.cap:
            y += 8
            p.fillRect(QRectF(0, y, W, 58), QColor(self._solid(T.SURFACE_3, .5)))
            d.text(p, 0, y + 4, W, 18, "Límite", T.text_font(11, 600), T.MUTED, Qt.AlignCenter)
            d.text(p, 0, y + 20, W, 32, str(run.cap), T.display_font(20), T.TEXT, Qt.AlignCenter)
            y += 72
        last = H - 40
        for m in s["equipo"]:
            if y + 38 > last:
                break
            self._spots[m["id"]] = QRectF(W / 2 - 18, y, 36, 36)
            if min(self._at("captura", m["id"]), self._at("saca", m["id"])) >= .5:
                d.sprite(p, W / 2 - 18, y, 36, m["especie"]["valor"], m["variocolor"], name_of(m),
                         m["estado"]["valor"])
            if m["id"] in s["dudas"]:
                d.text(p, W - 16, y - 4, 14, 20, "?", T.display_font(15), T.TEXT, Qt.AlignCenter)
            y += 42
        if y <= last:
            self._spots[M.PC] = QRectF(W / 2 - 23, last, 46, 40)
            M.pc_icon(p, W / 2 - 11, last + 8, 22, 1 - self._at("pc", next(iter(self.moment.who)))
                      if self.moment and self.moment.kind == "pc" else 0)

    def _strip_moment(self, p):
        """Plegado no hay sitio para más: estrellas sobre el Pokémon, la llama o el PC."""
        m = self.moment
        for who in m.who:
            t = m.part(who, self._ms)
            spot = self._spots.get(M.PC if m.kind == "pc" else who) or QRectF(self.width() / 2 - 15, 74, 30, 30)
            c = spot.center()
            bad = m.kind in ("cae", "duda", "vida", "derrota")
            M.ring(p, c.x(), c.y(), M.seg(t, .1, .6), 30, T.DANGER if bad else T.LIVE)
            if bad:
                M.ash(p, c.x(), c.y(), t, 16, 10)
            else:
                M.stars(p, c.x(), c.y(), t, 12, 34, 5, 3)
