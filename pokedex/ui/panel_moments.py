"""Los momentos del panel: qué se celebra, cuánto dura y qué se dibuja encima.

Un momento sale de comparar cómo estaba la partida y cómo ha quedado (`between`), así que da igual
si lo has apuntado tú o lo ha leído el panel del juego. El tablero los pone en cola y los pinta de
uno en uno; lo que les pasa a varios a la vez (sube de nivel todo el equipo) es un solo momento.

Las funciones `paint_*` van encima de todo y no saben nada del estado: reciben sitio y tiempo.
"""
from __future__ import annotations

import functools
import math
import random
from dataclasses import dataclass, field
from typing import NamedTuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from ..panel.state import FAINTED, Run, name_of
from . import panel_draw as d
from . import theme as T

LIVES, PC = "vidas", "pc"
# Lo que dura en ms y cuánto espera cada uno al anterior si son varios
SPAN = {"nivel": (1700, 130), "evoluciona": (3200, 0), "captura": (3700, 0), "saca": (1900, 260),
        "revive": (1500, 160), "pc": (2600, 220), "medalla": (2000, 220), "duda": (900, 110),
        "cae": (1700, 170), "vida": (1300, 0), "gana": (1300, 0), "derrota": (2700, 0),
        "liga": (3600, 0)}
# En qué punto cambia lo que se ve: el número, la figura, la llama…
TURN = {"nivel": .32, "evoluciona": .62, "captura": .5, "saca": .5, "pc": .58, "medalla": .42,
        "vida": .4, "gana": .34}
ALONE = {"evoluciona", "captura", "derrota", "liga"}      # estos van siempre de uno en uno
LONG_QUEUE = 10


@dataclass
class Moment:
    kind: str
    who: dict                                    # quién -> (antes, después), o None
    starts: dict = field(default_factory=dict)   # de dónde sale la bola de cada uno (QRectF)

    @property
    def length(self) -> float:
        base, wait = SPAN[self.kind]
        return base + wait * (len(self.who) - 1)

    def part(self, key, ms: float) -> float:
        """Avance (0 a 1) de uno de los suyos."""
        base, wait = SPAN[self.kind]
        return seg((ms - wait * list(self.who).index(key)) / base, 0, 1)


class Facts(NamedTuple):
    lives: int
    team: dict
    pc: frozenset
    graves: frozenset
    medals: frozenset
    league: bool
    down: frozenset
    losses: int


def facts(run: Run) -> Facts:
    s = run.s
    return Facts(
        run.lives, {m["id"]: (m["nivel"]["valor"], m["especie"]["valor"], name_of(m)) for m in s["equipo"]},
        frozenset(m["id"] for m in s["reserva"]), frozenset(m["id"] for m in s["cementerio"]),
        frozenset(i for i, g in run.medals if g["conseguido"]["valor"]),
        any(g["tipo"] == "liga" and g["conseguido"]["valor"] for g in s["gimnasios"]),
        frozenset(m["id"] for m in s["equipo"] if m["estado"]["valor"] == FAINTED),
        s["contadores"]["derrotas"]["valor"])


def between(a: Facts, b: Facts) -> list[Moment]:
    """Lo que ha pasado entre dos fotos de la partida, en el orden en que se cuenta."""
    both = [i for i in b.team if i in a.team]
    out = [Moment("nivel", {i: (a.team[i][0], b.team[i][0]) for i in both
                            if b.team[i][0] > a.team[i][0]})]
    out += [Moment("evoluciona", {i: (a.team[i][1:], b.team[i][1:])}) for i in both
            if a.team[i][1] and b.team[i][1] and a.team[i][1] != b.team[i][1]]
    out.append(Moment("medalla", {i: None for i in sorted(b.medals - a.medals)}))
    new = [i for i in b.team if i not in a.team and i not in a.graves]
    out += [Moment("captura", {i: None}) for i in new if i not in a.pc]
    out.append(Moment("saca", {i: None for i in new if i in a.pc}))
    out.append(Moment("revive", {i: None for i in b.team if i in a.graves - b.graves}))
    out.append(Moment("pc", {i: None for i in b.pc - a.pc}))
    out.append(Moment("duda", {i: None for i in both if i in b.down - a.down}))
    out.append(Moment("cae", {i: None for i in b.team if i in b.graves - a.graves}))
    if b.lives != a.lives:
        out.append(Moment("vida" if b.lives < a.lives else "gana", {LIVES: (a.lives, b.lives)}))
    if b.losses > a.losses:
        out.append(Moment("derrota", {"": None}))
    if b.league and not a.league:
        out.append(Moment("liga", {"": None}))
    return [m for m in out if m.who]


def enqueue(queue: list[Moment], new: Moment):
    """A la cola. Si ya espera uno igual, se juntan."""
    same = None if new.kind in ALONE else next((m for m in queue if m.kind == new.kind), None)
    if same is None:
        queue.append(new)
        del queue[LONG_QUEUE:]
        return
    for who, change in new.who.items():
        old = same.who.get(who)
        same.who[who] = (old[0], change[1]) if old and change else change
    same.starts.update(new.starts)


# --- tiempos y curvas -----------------------------------------------------------------------------
def seg(t: float, a: float, b: float) -> float:
    """Avance dentro del tramo de a a b."""
    return max(0.0, min(1.0, (t - a) / (b - a)))


def out(t: float) -> float:
    return 1 - (1 - t) ** 3


def back(t: float) -> float:
    """Se pasa un poco y vuelve."""
    return 1 + 2.7 * (t - 1) ** 3 + 1.7 * (t - 1) ** 2


def bump(t: float) -> float:
    """Sube y baja: 0, 1, 0."""
    return math.sin(math.pi * t)


# --- piezas ---------------------------------------------------------------------------------------
STAR = d._ngon(5, 1, -90, .46)
SPARK = d._ngon(4, 1, -90, .28)


@functools.lru_cache(maxsize=64)
def _spray(n: int, seed: int) -> tuple:
    """Hacia dónde sale cada chispa: siempre igual para el mismo suceso, repartidas en círculo."""
    rng = random.Random(seed * 31 + n)
    return tuple((math.tau * (k + rng.uniform(-.35, .35)) / n, rng.uniform(.55, 1), rng.uniform(.6, 1),
                  rng.uniform(-260, 260), rng.uniform(0, .22), rng.random()) for k in range(n))


def _shape(p: QPainter, shape, x, y, size, turn, color):
    p.save()
    p.translate(x, y)
    p.rotate(turn)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPolygon(QPolygonF([QPointF(a * size, b * size) for a, b in shape]))
    p.restore()


def stars(p: QPainter, cx, cy, t, n=14, reach=60.0, size=7.0, seed=1, colors=(T.LIVE, T.TEXT, T.ACCENT_HOVER),
          fall=.5):
    """Estrellitas que saltan en todas direcciones, giran, caen un poco y se apagan."""
    if not 0 < t < 1:
        return
    p.save()
    for k, (angle, far, big, spin, late, _) in enumerate(_spray(n, seed)):
        u = seg(t, late, late + .78)
        if 0 < u < 1:
            r = reach * far * out(u)
            p.setOpacity(1 - u ** 3)
            _shape(p, STAR if k % 3 else SPARK, cx + math.cos(angle) * r,
                   cy + math.sin(angle) * r + reach * fall * u * u, size * big * min(1, u * 9) * (1 - .6 * u),
                   spin * u, colors[k % len(colors)])
    p.restore()


def gather(p: QPainter, cx, cy, t, reach=46.0, n=12, seed=4):
    """Lucecitas que se juntan en el centro."""
    if not 0 < t < 1:
        return
    p.save()
    for angle, far, big, _, late, _ in _spray(n, seed):
        u = (t * 2.2 + late * 4) % 1
        r = reach * far * (1 - u)
        p.setOpacity(bump(u) * min(1, t * 5))
        _shape(p, SPARK, cx + math.cos(angle + u) * r, cy + math.sin(angle + u) * r, 5 * big, 0, T.TEXT)
    p.restore()


def ash(p: QPainter, cx, cy, t, wide=60.0, n=14, seed=2, colors=(T.DANGER, T.BORDER_STRONG, T.FAINT)):
    """Trocitos que se levantan y se deshacen."""
    if not 0 < t < 1:
        return
    p.save()
    for k, (angle, far, big, spin, late, x) in enumerate(_spray(n, seed)):
        u = seg(t, late, late + .78)
        if 0 < u < 1:
            p.setOpacity(1 - u)
            _shape(p, d.MEDALS[1], cx + (x - .5) * 2 * wide + math.sin(angle + u * 4) * 8,
                   cy - 46 * far * out(u), 4.5 * big * (1 - .5 * u), spin * u, colors[k % len(colors)])
    p.restore()


def ring(p: QPainter, cx, cy, t, reach=44.0, color=T.LIVE, width=4.0):
    if 0 < t < 1:
        p.save()
        p.setOpacity(1 - t)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(color), max(.4, width * (1 - t))))
        p.drawEllipse(QPointF(cx, cy), reach * out(t), reach * out(t))
        p.restore()


def rays(p: QPainter, cx, cy, t, near=16.0, far=40.0, n=10, color=T.LIVE):
    if 0 < t < 1:
        p.save()
        p.translate(cx, cy)
        p.setPen(QPen(QColor(color), 3 * (1 - t) + .3, Qt.SolidLine, Qt.RoundCap))
        for _ in range(n):
            p.rotate(360 / n)
            p.drawLine(QPointF(0, -near - (far - near) * out(t) * .7), QPointF(0, -near - (far - near) * out(t)))
        p.restore()


def ball(p: QPainter, cx, cy, r, turn=0.0, opened=0.0):
    """La bola de captura, con nuestros colores. `opened` separa las dos mitades."""
    p.save()
    p.translate(cx, cy)
    p.rotate(turn)
    p.setOpacity(p.opacity() * (1 - opened))
    box, gap = QRectF(-r, -r, 2 * r, 2 * r), r * .9 * opened
    edge = QPen(QColor(T.SINK), max(1.2, r * .13))
    for start, color, shift in ((0, T.ACCENT, -gap), (180, T.TEXT, gap)):
        p.setPen(edge)
        p.setBrush(QColor(color))
        p.drawChord(box.translated(0, shift), start * 16, 180 * 16)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 90))
    p.drawEllipse(QRectF(-r * .62, -r * .72 - gap, r * .5, r * .3))
    if not opened:
        p.setBrush(QColor(T.SINK))
        p.drawRect(QRectF(-r, -r * .1, 2 * r, r * .2))
        p.setPen(edge)
        p.setBrush(QColor(T.LIVE))
        p.drawEllipse(QPointF(0, 0), r * .27, r * .27)
    p.restore()


def pc_icon(p: QPainter, x, y, w, glow=0.0):
    """El PC: pantalla, pie y una lucecita. `glow` enciende la pantalla."""
    h = w * .7
    p.save()
    p.setPen(QPen(QColor(T.mix(T.MUTED, T.LIVE, glow)), 1.8, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
    p.setBrush(QColor(T.mix(T.SURFACE_3, T.LIVE, glow * .9)))
    p.drawRect(QRectF(x, y, w, h))
    p.drawLine(QPointF(x + w * .5, y + h), QPointF(x + w * .5, y + h + w * .16))
    p.drawLine(QPointF(x + w * .24, y + h + w * .18), QPointF(x + w * .76, y + h + w * .18))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(T.mix(T.MUTED, T.ON_ACCENT, glow)))
    p.drawEllipse(QPointF(x + w * .5, y + h * .5), w * .11, w * .11)
    p.restore()


# --- la bola por el aire ----------------------------------------------------------------------------
def arc(a: QPointF, b: QPointF, high: float, t: float) -> QPointF:
    return QPointF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t - 4 * high * t * (1 - t))


def _flying(p, a, b, high, t, r, turn):
    """La bola y la estela que deja."""
    p.save()
    for k in range(4, 0, -1):
        q = t - k * .045
        if q > 0:
            p.setOpacity(.26 - .05 * k)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T.LIVE))
            at = arc(a, b, high, q)
            p.drawEllipse(at, r * (1 - .16 * k), r * (1 - .16 * k))
    p.restore()
    at = arc(a, b, high, t)
    ball(p, at.x(), at.y(), r, turn)


def paint_capture(p: QPainter, spot: QRectF, t: float, r: float):
    """Salta desde la izquierda, bota en la fila, se menea y se abre."""
    c = spot.center()
    down = QPointF(c.x(), c.y() + 3)
    if t < .22:
        u = seg(t, 0, .22)
        _flying(p, QPointF(-r * 1.5, c.y() + 46), down, 104, u, r, -520 * (1 - u))
    elif t < .36:                                        # dos botes, cada vez más bajos
        u, high = (seg(t, .22, .30), 24) if t < .30 else (seg(t, .30, .36), 8)
        ball(p, down.x(), down.y() - high * bump(u), r, 30 * bump(u) * (1 if high > 10 else -1))
    elif t < TURN["captura"] - .02:
        u = seg(t, .36, .48)
        ball(p, down.x() + 3 * math.sin(u * math.tau * 2), down.y(), r, 17 * math.sin(u * math.tau * 2))
    else:
        u = seg(t, .48, .60)
        if u < 1:
            _flash(p, c, r * 2.6, 1 - u)
            ball(p, down.x(), down.y(), r * (1 + .25 * u), 0, max(.01, u))
    ring(p, down.x(), down.y() + r * .5, seg(t, .22, .34), r * 2, T.TEXT, 2.5)
    ring(p, c.x(), c.y(), seg(t, .49, .68), 56)
    stars(p, c.x(), c.y(), seg(t, .49, .92), 16, 66, 7.5, 5)


def paint_withdraw(p: QPainter, start: QPointF, spot: QRectF, t: float, r: float):
    c = spot.center()
    if t < TURN["saca"] - .06:
        u = seg(t, 0, .44)
        _flying(p, start, c, 60, u, r, 420 * u)
        return
    u = seg(t, .44, .62)
    if u < 1:
        _flash(p, c, r * 2.4, 1 - u)
        ball(p, c.x(), c.y(), r * (1 + .2 * u), 0, max(.01, u))
    ring(p, c.x(), c.y(), seg(t, .46, .75), 46)
    stars(p, c.x(), c.y(), seg(t, .46, 1), 10, 50, 6, 8)


def paint_store(p: QPainter, start: QPointF | None, pc: QRectF, t: float, r: float, W: float):
    """De su fila al PC. Sin `start` es una captura: entra por la izquierda, bota y salta dentro."""
    c, land = QPointF(pc.x() + 23, pc.center().y() - 4), TURN["pc"]
    if t < land:
        spot, half = start or QPointF(W * .46, pc.y() - 58), 0 if start else land * .5
        if t < half:
            u = seg(t, 0, half)
            _flying(p, QPointF(-r * 1.5, pc.y() - 120), spot, 86, u, r, -560 * (1 - u))
        else:
            u = seg(t, half, land)
            _flying(p, spot, c, 84, u, r * (1 - .45 * seg(u, .75, 1)), -560 * u)
    if not start:
        ring(p, W * .46, pc.y() - 58 + r * .6, seg(t, land * .5, land * .8), r * 2, T.TEXT, 2.5)
    ring(p, c.x(), c.y(), seg(t, land, land + .3), 40)
    stars(p, c.x(), c.y(), seg(t, land, 1), 12, 58, 6.5, 6, fall=.1)


def _flash(p: QPainter, c: QPointF, r: float, power: float):
    p.save()
    p.setPen(Qt.NoPen)
    for k, a in ((1.0, .25), (.66, .4), (.36, .8)):
        p.setBrush(QColor(255, 255, 255, int(255 * a * power)))
        p.drawEllipse(c, r * k, r * k)
    p.restore()


def paint_evolution(p: QPainter, spot: QRectF, t: float):
    c, turn = spot.center(), TURN["evoluciona"]
    gather(p, c.x(), c.y(), seg(t, .04, turn))
    u = seg(t, turn - .03, turn + .14)
    if 0 < u < 1:
        _flash(p, c, 70 * out(u), 1 - u)
    ring(p, c.x(), c.y(), seg(t, turn, turn + .24), 72, T.TEXT, 5)
    ring(p, c.x(), c.y(), seg(t, turn + .06, turn + .32), 58)
    stars(p, c.x(), c.y(), seg(t, turn, 1), 22, 88, 8.5, 9)


def paint_level(p: QPainter, spot: QRectF, number: QPointF, t: float, gained: int):
    turn = TURN["nivel"]
    u = seg(t, turn, .95)
    stars(p, number.x(), number.y(), u, 15, 54, 7.5, 3)
    ring(p, number.x(), number.y(), seg(t, turn, turn + .3), 38)
    c = spot.center()
    stars(p, c.x(), c.y(), seg(t, turn + .04, 1), 9, 44, 6, 7)
    if 0 < u < 1:
        p.save()
        p.setOpacity(min(1, 3 * (1 - u)))
        x = number.x() - 112                         # a la izquierda de «Nv.», si cabe
        x = number.x() + 6 if x < spot.right() + 60 else x
        d.text(p, x, number.y() - 6 - 18 * out(u), 44, 20, f"+{gained}", T.display_font(15), T.LIVE,
               d.RIGHT)
        p.restore()


def paint_fall(p: QPainter, row: QRectF, spot: QRectF, t: float):
    edge = row.x() + (row.width() + 90) * seg(t, .12, .62) - 40
    if row.x() < edge < row.right() + 20:
        stars(p, edge, row.center().y(), .45, 7, 34, 5, int(t * 40), (T.DANGER, T.TEXT))
    c = spot.center()
    ash(p, c.x(), c.y() + 8, seg(t, .42, 1), row.width() * .16, 12, 2)
    ash(p, row.center().x() + 30, c.y() + 6, seg(t, .5, 1), row.width() * .32, 14, 11)


def paint_medal(p: QPainter, c: QPointF, t: float):
    turn = TURN["medalla"]
    ring(p, c.x(), c.y(), seg(t, turn, turn + .3), 52, width=5)
    rays(p, c.x(), c.y(), seg(t, turn, turn + .34), 17, 50, 12)
    rays(p, c.x(), c.y(), seg(t, turn + .16, turn + .5), 15, 34, 8, T.TEXT)
    stars(p, c.x(), c.y(), seg(t, turn, 1), 16, 72, 7.5, 12)


def paint_flame(p: QPainter, c: QPointF, t: float, won: bool):
    if won:
        ring(p, c.x(), c.y(), seg(t, .34, .7), 40)
        stars(p, c.x(), c.y(), seg(t, .34, 1), 12, 50, 6.5, 13)
    else:
        ash(p, c.x(), c.y(), seg(t, .3, 1), 13, 13, 14, (T.LIVE, T.ACCENT, T.BORDER_STRONG))


def paint_revive(p: QPainter, spot: QRectF, t: float):
    c = spot.center()
    ring(p, c.x(), c.y(), seg(t, 0, .5), 54, T.TEXT)
    stars(p, c.x(), c.y() + 10, seg(t, .05, 1), 16, 62, 7, 15, fall=-.5)


def paint_banner(p: QPainter, W: float, H: float, t: float, good: bool, sub: str):
    """Derrota o Liga: dos bandas en diagonal se cierran sobre el panel y se vuelven a abrir."""
    come, leave = out(seg(t, 0, .14)), seg(t, .86, 1) ** 2
    on = come * (1 - leave)
    if on <= 0:
        return
    main, h = T.LIVE if good else T.DANGER, min(150.0, H * .3)
    top, cut = H * .40 - h / 2, h * T.CUT
    p.save()
    p.setOpacity(on * (.62 if good else .74))
    p.fillRect(QRectF(0, 0, W, H), QColor(T.SINK))
    p.setOpacity(1)
    p.save()
    p.translate(W / 2, top + h / 2)
    p.rotate(-7)                                    # torcidas: se cruzan como un tajo
    p.translate(-W / 2, -top - h / 2)
    far = (W + cut + 80) * (1 - come + leave)
    for way, y, thick, color in ((-1, top - 9, 6, main), (1, top + h + 3, 6, main), (-1, top, h, T.BG)):
        x = way * far * (1 if color == main else 1.15)
        d.poly(p, [(x - 30, y), (x + W + 30, y), (x + W + 30, y + thick), (x - 30, y + thick)], color)
    if t > .1 and not leave:
        hit = seg(t, .12, .26)
        shake = 0 if good else 7 * math.sin(hit * 34) * (1 - hit)
        size = 1 + 1.4 * (1 - out(hit))
        p.save()
        p.setOpacity(min(1, hit * 3))
        p.translate(W / 2 + shake, top + h * .42)
        p.scale(size, size)
        d.text(p, -W / 2, -26, W, 52, "¡Liga superada!" if good else "Derrota",
               T.display_font((26 if good else 40) if W >= 400 else (18 if good else 30)), main, Qt.AlignCenter)
        p.restore()
        p.setOpacity(min(1, seg(t, .22, .32)))
        d.text(p, 0, top + h * .42 + 28, W, 24, sub, T.text_font(15, 600), T.TEXT, Qt.AlignCenter)
        p.setOpacity(1)
    p.restore()
    if good:
        for k, (x, y, a, b) in enumerate(((.2, .2, .12, .55), (.8, .24, .22, .68), (.35, .68, .32, .8),
                                          (.72, .72, .42, .92), (.5, .4, .16, .62))):
            stars(p, W * x, H * y, seg(t, a, b), 18, 110, 9, 20 + k)
    else:
        ash(p, W / 2, top + h + 40, seg(t, .15, .85), W * .45, 26, 30)
    p.restore()
