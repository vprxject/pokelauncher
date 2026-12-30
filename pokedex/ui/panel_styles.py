"""Los fondos pintados de los diseños del panel, según datos/estilos.json (ver panel_designs.py).

Cada juego y variante dice allí qué motivo lleva, con qué colores y qué se mueve. Aquí hay pocos
motivos, con parámetros: los juegos hermanos comparten composición. Todo se inclina a 20°, como
la V.

`bloque` y `opacidad` tiñen los bloques del panel, y `tope` es lo más claro que se ve a través de
ellos: así el texto se lee siempre (lo comprueban las pruebas). Un fondo son dos cosas:

- `Scene.pix`: lo quieto. Se pinta una vez por tamaño.
- `Scene.motes`: lo que se mueve, siempre dibujos pequeños ya preparados. Cada uno aparece y se
  apaga dentro de su vuelta, y en LOOP segundos caben vueltas enteras: el bucle no salta.
"""
from __future__ import annotations

import functools
import json
import math
import random

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRadialGradient, QRegion)

from ..logs import log
from ..panel import designs, games
from . import theme

LOOP = 12.0                # segundos
THIN = 7                   # el alto de un trazo de luz
NARROW, SLICE = 200, 320   # más estrecho (plegado): se ve un trozo de un panel de SLICE de ancho


@functools.cache
def _styles() -> dict:
    try:
        raw = json.loads((games.DATA / "estilos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.error("Panel: estilos.json no se puede leer (%s). Se usan los degradados", e)
        return {}
    return raw if isinstance(raw, dict) else {}


def style(design: str) -> dict | None:
    """El estilo de ese diseño, o None si no tiene: entonces, el degradado de siempre."""
    key, variant = designs.split(design)
    entry = _styles().get(key)
    st = entry.get(variant) if isinstance(entry, dict) else None
    return st if isinstance(st, dict) and st.get("motivo") in MOTIFS else None


def _c(color: str, alpha: float = 1.0) -> QColor:
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def _path(points, closed: bool = True) -> QPainterPath:
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(*q) for q in points]))
    if closed:
        path.closeSubpath()
    return path


class Frame:
    """El sitio donde se pinta. `at` inclina: lo vertical queda a 20°."""

    def __init__(self, w: float, h: float):
        self.w, self.h = w, h
        self.lines: list[list[tuple[float, float]]] = []       # caminos por los que corre la luz
        self.points: list[tuple[float, float]] = []            # sitios donde titila

    def at(self, x: float, y: float) -> tuple[float, float]:
        """x e y de 0 a 1."""
        return x * self.w - (y - .5) * self.h * theme.CUT, y * self.h


# --- motivos ----------------------------------------------------------------------------------
def filos(p: QPainter, f: Frame, st: dict):
    """Hojas facetadas, de atrás a delante. `punta`: lo afiladas que son. Una puede llevar su color."""
    tip = st.get("punta", 1.6)
    for x, wide, top, end, near, *own in st["hojas"]:
        w = wide * f.w / 2
        sharp = min(.45, 2 * w * tip / f.h)                    # lo que ocupa la punta, en alto
        dx = w / f.w
        a, ridge, foot = f.at(x, top), f.at(x + dx * .18, top + sharp), f.at(x + dx * .18, end)
        l1, l2 = f.at(x - dx, top + sharp * .82), f.at(x - dx, end)
        r1, r2 = f.at(x + dx, top + sharp), f.at(x + dx, end)
        for pts, color, much in (((a, l1, l2, foot, ridge), own[0] if own else st["tinta"], near),
                                 ((a, ridge, foot, r2, r1), st["sombra"], near)):
            g = QLinearGradient(QPointF(*a), QPointF(*foot))
            g.setColorAt(0, _c(color, much))
            g.setColorAt(1, _c(color, much * .12))
            p.fillPath(_path(pts), g)
        for pts, thick, much in (((l2, l1, a), 2.0, 1.0), ((foot, ridge, a), 1.0, .6), ((r2, r1, a), 1.0, .45)):
            g = QLinearGradient(QPointF(*a), QPointF(*foot))
            g.setColorAt(0, _c(st["luz"], much))
            g.setColorAt(.75, _c(st["luz"], much * .15))
            p.setPen(QPen(g, thick * st.get("filo", 1), Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(_path(pts, False))
        for k in range(st.get("bandas", 0)):                   # placas: juntas que siguen el pico
            down = (end - top - sharp) * (k + 1) / (st["bandas"] + 1) * .8
            seam = [(q[0] - down * f.h * theme.CUT, q[1] + down * f.h) for q in (l1, ridge, r1)]
            _stroke(p, seam, st, 1.3, near * .7, f)
            f.lines.append(seam)
        f.lines += [[l2, l1, a], [foot, ridge, a]]
        f.points += [a, l1]


def astro(p: QPainter, f: Frame, st: dict):
    """Un cuerpo grande con su halo y su órbita, y sus fases en fila a 20°. `fase`: 0 llena, 1 nueva."""
    rng = random.Random(st.get("semilla", 1))
    x, y, r = st["sitio"][0] * f.w, st["sitio"][1] * f.h, st["radio"] * f.w
    for _ in range(st.get("estrellas", 60)):
        s = rng.choice((.6, .8, 1.1, 1.6))
        p.setPen(Qt.NoPen)
        p.setBrush(_c(st["luz"], rng.uniform(.15, .6)))
        p.drawEllipse(QPointF(rng.random() * f.w, rng.random() * f.h), s, s)
    halo = QRadialGradient(QPointF(x, y), r * 2.3)
    halo.setColorAt(0, _c(st["tinta"], .55))
    halo.setColorAt(.43, _c(st["tinta"], .42))
    halo.setColorAt(.44, _c(st["tinta"], .30))
    halo.setColorAt(1, _c(st["tinta"], 0))
    p.fillRect(QRectF(0, 0, f.w, f.h), halo)
    p.setBrush(Qt.NoBrush)
    for k, much in ((1.34, .38), (1.72, .2)):                  # órbitas
        p.setPen(QPen(_c(st["luz"], much), 1))
        p.drawEllipse(QPointF(x, y), r * k, r * k)
        f.lines.append([(x + r * k * math.cos(a), y + r * k * math.sin(a))
                        for a in (math.radians(120 + 6 * i) for i in range(31))])
    rays = st.get("rayos", 0)
    for i in range(rays):                                      # largos y cortos, girados con el corte
        a, half, long = 2 * math.pi * i / rays + .35, math.pi / rays * .62, r * (2.6 if i % 2 else 1.75)
        tip = x + long * math.cos(a), y + long * math.sin(a)
        g = QRadialGradient(QPointF(x, y), long)
        g.setColorAt(.3, _c(st["tinta"], .8))
        g.setColorAt(1, _c(st["tinta"], .05))
        near = [(x + r * 1.1 * math.cos(a + s), y + r * 1.1 * math.sin(a + s)) for s in (-half, half)]
        p.fillPath(_path([near[0], tip, near[1]]), g)
        _stroke(p, [near[0], tip], st, 1.3, .65, f)
        f.lines.append([near[0], tip])
        f.points.append(tip)
    _moon(p, x, y, r, st.get("fase", .5), st, 1)
    for i in range(5):                                         # las fases, bajando a 20°
        cx, cy = f.at(st.get("fila", .3), .52 + .085 * i)
        _moon(p, cx, cy, f.w * .038, 0 if rays else abs(i - 2) / 2.4, st, .9, -1 if i > 2 else 1)
        f.points.append((cx, cy))
    for px, wide, top, end, color in st.get("prismas", ()):    # cristales que parten la luz
        a, b, c, e = f.at(px, top), f.at(px + wide, top + wide * .5), f.at(px + wide * .7, end), f.at(px - wide * .5, end - wide)
        for pts, much in (((a, b, c, e), .34), ((a, b, c), .22)):
            p.fillPath(_path(pts), _c(color, much))
        _stroke(p, [e, a, b], st, 1.4, .9, f)
        _stroke(p, [a, c], st, 1, .5, f)
        f.lines += [[e, a, b], [c, a]]
        f.points += [a, b]
    f.points += [(rng.random() * f.w, rng.random() * f.h) for _ in range(26)]


def _moon(p, x, y, r, phase, st, much, side=1):
    disc, bite = QPainterPath(), QPainterPath()
    disc.addEllipse(QPointF(x, y), r, r)
    p.fillPath(disc, _c(st["sombra"], much * .75))
    bite.addEllipse(QPointF(x + side * r * 2.05 * (1 - phase), y - r * .5 * (1 - phase)), r * 1.02, r * 1.02)
    lit = disc.subtracted(bite) if phase > 0 else disc
    g = QLinearGradient(QPointF(x - r, y - r), QPointF(x + r * .6, y + r))
    g.setColorAt(0, _c(st["luz"], much))
    g.setColorAt(1, _c(st["tinta"], much * .75))
    p.fillPath(lit, g)
    p.setPen(QPen(_c(st["luz"], much * .5), 1))
    p.setBrush(Qt.NoBrush)
    p.drawPath(disc)


def cintas(p: QPainter, f: Frame, st: dict):
    """Franjas que serpentean a lo largo del corte. `pico`: 0, aire o agua; 1, roca partida."""
    beak, n = st.get("pico", 0), 48

    def wave(v):
        soft, hard = math.sin(v), 2 / math.pi * math.asin(math.sin(v))
        return soft * (1 - beak) + hard * beak

    for x, wide, amp, turns, start, near, *own in st["franjas"]:
        ys = [-.05 + 1.1 * i / n for i in range(n + 1)]
        mid = [x + amp * wave(2 * math.pi * (turns * y + start)) for y in ys]
        half = [wide / 2 * (.35 + .65 * math.sin(math.pi * min(1, max(0, y))) ** .8) for y in ys]
        left = [f.at(m - k, y) for m, k, y in zip(mid, half, ys)]
        right = [f.at(m + k, y) for m, k, y in zip(mid, half, ys)]
        g = QLinearGradient(QPointF(*f.at(x - wide / 2 - amp, .5)), QPointF(*f.at(x + wide / 2 + amp, .5)))
        g.setColorAt(0, _c(own[0] if own else st["tinta"], near))
        g.setColorAt(.55, _c(st["sombra"], near * .8))
        g.setColorAt(1, _c(st["sombra"], near * .1))
        p.fillPath(_path(left + right[::-1]), g)
        p.setBrush(Qt.NoBrush)
        for k, much, thick in ((0, 1, 1.8), (.3, .5, 1), (.62, .28, 1)):       # el canto y sus hilos
            pts = [(a[0] + (b[0] - a[0]) * k, a[1]) for a, b in zip(left, right)]
            g = QLinearGradient(0, 0, 0, f.h)
            for at, v in ((0, .1), (.3, 1), (.7, .8), (1, .1)):
                g.setColorAt(at, _c(st["luz"], much * v * min(1, near * 1.5)))
            p.setPen(QPen(g, thick * st.get("filo", 1), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(_path(pts, False))
            if k < .5:
                f.lines.append(pts[::-1])                      # la luz sube
        for k in range(st.get("talla", 0)):                    # surcos en uve, tallados de lado a lado
            i = 3 + k * (n - 6) // st["talla"]
            a, b, c = left[i], f.at(mid[i + 1], ys[i + 1]), right[i]
            low = [left[i + 1], f.at(mid[i + 2], ys[i + 2]), right[i + 1]]
            p.fillPath(_path([a, b, c, *low[::-1]]), _c(st["sombra"], near * .75))
            _stroke(p, [a, b, c], st, 1.1, near * .8, f)
            f.points.append(b)
        f.points += left[6::9]


def laminas(p: QPainter, f: Frame, st: dict):
    """Láminas almendradas a lo largo del corte: hojas con sus nervios o, con `nervios` a 0, lenguas de fuego."""
    n, veins, sway = 26, st.get("nervios", 0), st.get("onda", 0)
    for x, wide, top, end, near, bend, *own in st["laminas"]:
        def spot(v, side):                                     # v: 0 en la punta, 1 en la base
            w = wide / 2 * math.sin(math.pi * v ** st.get("panza", .8)) ** .9
            return f.at(x + bend * math.sin(math.pi * v) + sway * math.sin(7 * v) * (1 - v) + side * w, top + (end - top) * v)
        steps = [i / n for i in range(n + 1)]
        color = own[0] if own else st["tinta"]
        for side, tone in ((-1, color), (1, st["sombra"])):
            g = QLinearGradient(QPointF(*spot(0, 0)), QPointF(*spot(1, 0)))
            g.setColorAt(0, _c(tone, near))
            g.setColorAt(1, _c(tone, near * .25))
            p.fillPath(_path([spot(v, side) for v in steps] + [spot(v, 0) for v in steps[::-1]]), g)
        if not veins:                                          # fuego: una lengua dentro de otra
            for k, much in ((.62, .5), (.3, .55)):
                pts = [spot(k0, s * k) for s, vs in ((-1, steps), (1, steps[::-1])) for k0 in (.28 + .72 * v for v in vs)]
                g = QLinearGradient(QPointF(*spot(.28, 0)), QPointF(*spot(1, 0)))
                g.setColorAt(0, _c(st["luz"], near * much * .35))
                g.setColorAt(1, _c(color, near * much))
                p.fillPath(_path(pts), g)
        edge = [spot(v, -1) for v in steps]
        for pts, thick, much in ((edge, 1.8, .9), ([spot(v, 1) for v in steps], 1.2, .5),
                                 *(([([spot(v, 0) for v in steps], 1.6, .8)]) if veins else ())):
            _stroke(p, pts, st, thick, much * min(1, near * 1.4), f)
        for i in range(veins):
            v = .12 + .74 * i / max(1, veins - 1)
            for side in (-1, 1):
                a, b, c = spot(min(1, v + .12), 0), spot(v + .03, side * .55), spot(max(.02, v - .06), side * .93)
                _stroke(p, [a, b, c], st, 1, .6 * near, f)
                if side < 0 and i % 2:
                    f.lines.append([a, b, c])
        f.lines += [edge[::-1], [spot(v, 0) for v in steps[::-1]]]
        f.points += [spot(0, 0), *edge[6:-6:6]]


def _stroke(p: QPainter, pts, st: dict, thick: float, much: float, f: Frame):
    """Una línea de luz que se apaga hacia los bordes del panel."""
    g = QLinearGradient(0, 0, 0, f.h)
    for at, v in ((0, .35), (.25, 1), (.7, .8), (1, .2)):
        g.setColorAt(at, _c(st["luz"], much * v))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(g, thick * st.get("filo", 1), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(_path(pts, False))


def abanico(p: QPainter, f: Frame, st: dict):
    """Lo que sale de un foco. `pieza`: "rayo", "pluma" (alas angulosas) o "rama" (ramas de luz)."""
    piece, rng = st["pieza"], random.Random(st.get("semilla", 1))
    for x, y, a0, a1, n, long, near, *own in st["focos"]:
        ox, oy, color = x * f.w, y * f.h, own[0] if own else st["tinta"]
        size = long * math.hypot(f.w, f.h * .7)

        def spot(r, a):
            return ox + r * math.cos(a), oy - r * math.sin(a)
        for i in range(n):
            a = math.radians(a0 + (a1 - a0) * i / max(1, n - 1))
            gap = math.radians(abs(a1 - a0) / max(1, n - 1))
            if piece == "rayo":
                r, half = size * (1 if i % 2 else .8), gap * (.3 if i % 2 else .16)
                g = QRadialGradient(QPointF(ox, oy), r)
                g.setColorAt(0, _c(st["luz"], near * .8))
                g.setColorAt(.35, _c(color, near * .7))
                g.setColorAt(1, _c(color, 0))
                p.fillPath(_path([(ox, oy), spot(r, a - half), spot(r, a + half)]), g)
                line = [spot(size * .08, a - half), spot(r * .92, a - half)]
                _stroke(p, line, st, 1.1, near * .6, f)
            elif piece == "pluma":
                r = size * (.62 + .38 * math.sin(math.pi * (i + 1) / (n + .6)))
                root, tip = spot(size * .06, a), spot(r, a)
                up, down, mid = spot(r * .72, a + gap * .62), spot(r * .55, a - gap * .42), spot(r * .66, a)
                for pts, tone in (((root, up, tip, mid), color), ((root, mid, tip, down), st["sombra"])):
                    g = QLinearGradient(QPointF(*tip), QPointF(*root))
                    g.setColorAt(0, _c(tone, near))
                    g.setColorAt(1, _c(tone, near * .2))
                    p.fillPath(_path(pts), g)
                line = [root, up, tip]
                _stroke(p, line, st, 1.6, near, f)
                _stroke(p, [root, mid, tip], st, 1, near * .45, f)
            else:
                line = _branch(p, f, st, spot(0, a), a, size * rng.uniform(.32, .42), 4.5 * near, 4, near, color, rng)
            f.lines.append(line)
            f.points.append(line[-1])


def _branch(p, f, st, at, a, size, thick, left, near, color, rng) -> list:
    """Una rama que se bifurca. Devuelve el camino más largo, de la raíz a la punta."""
    mid = at[0] + size * .5 * math.cos(a + .16), at[1] - size * .5 * math.sin(a + .16)
    end = at[0] + size * math.cos(a), at[1] - size * math.sin(a)
    for w, tone, much in ((thick * 4, color, .16), (thick * 1.6, color, .5), (max(.8, thick * .5), st["luz"], .85)):
        p.setPen(QPen(_c(tone, near * much), w * st.get("filo", 1), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(_path([at, mid, end], False))
    if not left:
        return [at, mid, end]
    ways = [_branch(p, f, st, end, a + turn * rng.uniform(.7, 1.2), size * rng.uniform(.62, .78), thick * .66,
                    left - 1, near, color, rng) for turn in (.42, -.42)]
    f.points.append(end)
    return [at, mid, *ways[left % 2]]


def aros(p: QPainter, f: Frame, st: dict):
    """Círculos concéntricos: ondas suaves o, con `nacar`, perlas con reflejos de color."""
    nacre = st.get("nacar", ())
    for x, y, radius, rings, near, *own in st["aros"]:
        cx, cy, r, color = x * f.w, y * f.h, radius * f.w, own[0] if own else st["tinta"]
        if nacre:
            g = QRadialGradient(QPointF(cx, cy), r, QPointF(cx - r * .38, cy - r * .42))
            g.setColorAt(0, _c(st["luz"], near))
            for i, tone in enumerate((*nacre, color)):
                g.setColorAt(.22 + .6 * i / len(nacre), _c(tone, near * .85))
            g.setColorAt(1, _c(st["sombra"], near))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawEllipse(QPointF(cx, cy), r, r)
        for i in range(rings):
            k = r * (1 + .13 * i if nacre else (i + 1) / rings)
            fade = near * (1 - i / rings) ** .8
            if not nacre:                                      # la onda: una banda que se apaga hacia dentro
                g = QRadialGradient(QPointF(cx, cy), k)
                g.setColorAt(0, _c(color, 0))
                g.setColorAt(max(.01, 1 - .9 / (i + 1)), _c(color, 0))
                g.setColorAt(1, _c(color, fade * .6))
                p.setPen(Qt.NoPen)
                p.setBrush(g)
                p.drawEllipse(QPointF(cx, cy), k, k)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(_c(st["luz"], fade * (.45 if nacre and i else .8)), 1.4 * st.get("filo", 1)))
            p.drawEllipse(QPointF(cx, cy), k, k)
            turn = 40 + 70 * i
            f.lines.append([(cx + k * math.cos(math.radians(turn + 9 * j)), cy - k * math.sin(math.radians(turn + 9 * j)))
                            for j in range(24)])
            f.points.append((cx + k * math.cos(2.2 + i), cy - k * math.sin(2.2 + i)))


def facetas(p: QPainter, f: Frame, st: dict):
    """Gemas talladas: anillos de triángulos, cada uno con la luz que le da."""
    n = st.get("caras", 8)
    for x, y, radius, near, *own in st["gemas"]:
        cx, cy, color = x * f.w, y * f.h, own[0] if own else st["tinta"]

        def spot(ring, i):
            r = radius * f.w * (.36, .72, 1)[ring]
            a = 2 * math.pi * (i + .5 * (ring % 2)) / n - math.pi / 2
            up = r * 1.25 * math.sin(a)
            return cx + r * math.cos(a) - up * theme.CUT, cy + up
        for i in range(n):
            faces = [((cx, cy), spot(0, i), spot(0, i + 1))]
            for ring in (0, 1):
                s = ring % 2                                   # el anillo de fuera va girado media cara
                faces += [(spot(ring, i), spot(ring, i + 1), spot(ring + 1, i + s)),
                          (spot(ring + 1, i + s), spot(ring + 1, i + s - 1), spot(ring, i))]
            for j, pts in enumerate(faces):
                mx, my = sum(q[0] for q in pts) / 3 - cx, sum(q[1] for q in pts) / 3 - cy
                lit = .5 + .5 * math.cos(math.atan2(my, mx) + 2.3 + .5 * (j % 3))
                p.setPen(QPen(_c(st["luz"], near * (.2 + .5 * lit)), .9 * st.get("filo", 1), Qt.SolidLine, Qt.RoundCap,
                              Qt.RoundJoin))
                p.setBrush(_c(theme.mix(st["sombra"], color, lit), near * .9))
                p.drawPath(_path(pts))
            f.lines.append([spot(0, i), spot(1, i), spot(2, i)])
            f.points += [spot(2, i), spot(1, i)]


def montes(p: QPainter, f: Frame, st: dict):
    """Montañas a la tinta, una detrás de otra, y un círculo de pincel."""
    x, y, r = st["sitio"][0] * f.w, st["sitio"][1] * f.h, st["radio"] * f.w
    ring = [(math.radians(100 + 5 * i), i / 66) for i in range(67)]
    brush = [(x + r * k * math.cos(a), y - r * k * math.sin(a)) for a, v in ring for k in (1 + .055 * (1 - v) ** .6,)]
    inner = [(x + r * k * math.cos(a), y - r * k * math.sin(a)) for a, v in ring for k in (1 - .07 * (1 - v) ** .6,)]
    p.fillPath(_path(brush + inner[::-1]), _c(st.get("circulo", st["luz"]), .55))
    f.lines.append(brush)
    for level, tall, seed, near, *own in st["montes"]:
        rng, n = random.Random(seed), 7
        tops = []
        for i in range(n + 1):
            up = tall * (rng.uniform(.55, 1) if i % 2 else rng.uniform(0, .35))
            tops.append(((i - .3 + rng.uniform(-.2, .2)) / (n - 1) * 1.15 * f.w, (level - up) * f.h))
        ridge = []
        for (ax, ay), (bx, by) in zip(tops, tops[1:]):         # laderas quebradas, no rectas
            ridge += [(ax, ay)] + [(ax + (bx - ax) * k + rng.uniform(-3, 3), ay + (by - ay) * k + rng.uniform(-9, 9))
                                   for k in (.25, .5, .75)]
        ridge.append(tops[-1])
        g = QLinearGradient(0, (level - tall) * f.h, 0, (level + .16) * f.h)
        g.setColorAt(0, _c(own[0] if own else st["tinta"], near))
        g.setColorAt(.6, _c(st["sombra"], near * .8))
        g.setColorAt(1, _c(st["sombra"], 0))
        p.fillPath(_path([(-20, f.h), *[(-20, ridge[0][1])], *ridge, (f.w + 20, ridge[-1][1]), (f.w + 20, f.h)]), g)
        for a, b in zip(ridge, ridge[1:]):                     # el pincel: más carga donde baja
            p.setPen(QPen(_c(st["luz"], near * .75), (2.6 if b[1] > a[1] else 1.1) * st.get("filo", 1), Qt.SolidLine,
                          Qt.RoundCap))
            p.drawLine(QPointF(*a), QPointF(*b))
        for px, py in tops[1::2]:                              # y trazos sueltos por la ladera
            for k in range(4):
                q = QPointF(px + 7 + 9 * k, py + (16 + 17 * k))
                p.setPen(QPen(_c(st["luz"], near * (.32 - .06 * k)), 1.6, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(q, q + QPointF(-13 - 3 * k, 26 + 9 * k))
        f.lines.append(ridge)
        f.points += tops[1::2]


def trazos(p: QPainter, f: Frame, st: dict):
    """Caminos que suben por el panel. `recto`: circuitos con nudos; si no, trazos orgánicos que se afinan."""
    rng = random.Random(st.get("semilla", 1))
    straight, n = st.get("recto", False), st["n"]
    for i in range(n):
        x, y = 1.25 * i / (n - 1) - .1, 1.04
        near = rng.uniform(.45, 1) * st.get("fuerza", 1)
        color = st["doradas"] if st.get("doradas") and i % 3 == 1 else st["tinta"]
        if straight:
            pts, knots = [(x, y)], []
            while y > -.05:
                y -= rng.uniform(.06, .17)
                pts.append((x, y))
                step = rng.choice((-1, 0, 1)) * .07
                if step:
                    x, y = x + step, y - abs(step) * f.w / f.h * 1.2
                    pts.append((x, y))
                if rng.random() < .5:
                    knots.append((x, y))
            pts = [f.at(*q) for q in pts]
            for w, tone, much in ((7, color, .22), (3, color, .55), (1.1, st["luz"], .9)):
                p.setPen(QPen(_c(tone, near * much), w * st.get("filo", 1), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(Qt.NoBrush)
                p.drawPath(_path(pts, False))
            for q in (f.at(*k) for k in knots):
                p.setPen(QPen(_c(st["luz"], near), 1.6 * st.get("filo", 1)))
                p.setBrush(_c(st["sombra"]))
                p.drawEllipse(QPointF(*q), 4.6, 4.6)
                f.points.append(q)
        else:
            a, b, wide = rng.random() * 6.28, rng.uniform(.7, 1.3), rng.uniform(.05, .13)
            steps = [k / 40 for k in range(41)]

            def spot(v, side):
                bend = .10 * math.sin(a + 5.2 * b * v) + .04 * math.sin(2 * a + 11 * v)
                return f.at(x + bend + side * wide * (1 - v) ** .8 * (.55 + .45 * math.sin(a + 9 * v) ** 2), 1.05 - 1.1 * v)
            left, right = [spot(v, -.5) for v in steps], [spot(v, .5) for v in steps]
            g = QLinearGradient(0, f.h, 0, 0)
            g.setColorAt(0, _c(color, near * .85))
            g.setColorAt(1, _c(st["sombra"], near * .5))
            p.fillPath(_path(left + right[::-1]), g)
            _stroke(p, left, st, 1.7, near * .9, f)
            _stroke(p, right, st, 1, near * .35, f)
            pts = left
            f.points += left[5:36:10]
        f.lines.append(pts)


MOTIFS = {fn.__name__: fn for fn in (filos, astro, cintas, laminas, abanico, aros, facetas, montes, trazos)}


# --- lo que se mueve --------------------------------------------------------------------------
def _sprite(kind: str, size: float, color: str, core: str, ratio: float) -> QPixmap:
    """Un dibujo pequeño, de `size` de lado. El trazo es fino y va tumbado, con la punta a la derecha."""
    tall = THIN if kind == "trazo" else size
    pix = QPixmap(max(2, math.ceil(size * ratio)), max(2, math.ceil(tall * ratio)))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.translate(size / 2, tall / 2)
    r = size / 2
    glow = QRadialGradient(QPointF(0, 0), r)
    if kind == "trazo":
        g = QLinearGradient(-r, 0, r, 0)
        g.setColorAt(0, _c(color, 0))
        g.setColorAt(.8, _c(color, .8))
        g.setColorAt(1, _c(core, 1))
        t = min(THIN / 2 - .5, max(1.0, size * .03))
        p.setBrush(g)
        p.drawPolygon(QPolygonF([QPointF(-r, 0), QPointF(r - t, -t), QPointF(r, 0), QPointF(r - t, t)]))
    else:
        for at, c, a in ((0, core, 1), (.16, core, .85), (.3, color, .4), (1, color, 0)) if kind == "brillo" \
                else ((0, core, .5), (.35, color, .16), (1, color, 0)):
            glow.setColorAt(at, _c(c, a))
        p.setBrush(glow)
        p.drawEllipse(QPointF(0, 0), r, r)
        if kind == "hoja":
            p.setPen(Qt.NoPen)
            leaf = QPainterPath(QPointF(-r * .8, 0))
            leaf.quadTo(QPointF(-r * .1, -r * .62), QPointF(r * .8, 0))
            leaf.quadTo(QPointF(-r * .1, r * .62), QPointF(-r * .8, 0))
            p.fillPath(leaf, _c(color, .85))
            p.setPen(QPen(_c(core, .8), max(.6, size * .05)))
            p.drawLine(QPointF(-r * .8, 0), QPointF(r * .6, 0))
        elif kind == "burbuja":
            p.setBrush(_c(color, .12))
            p.setPen(QPen(_c(core, .8), max(.7, size * .06)))
            p.drawEllipse(QPointF(0, 0), r * .62, r * .62)
            p.drawArc(QRectF(-r * .4, -r * .4, r * .8, r * .8), 100 * 16, 60 * 16)
        elif kind == "rombo":
            p.setBrush(_c(color, .55))
            p.setPen(QPen(_c(core, .9), max(.6, size * .05)))
            p.drawPolygon(QPolygonF([QPointF(*v) for v in ((0, -r * .8), (r * .42, 0), (0, r * .8), (-r * .42, 0))]))
        elif kind == "estrella":
            q = r * .09
            p.setBrush(_c(core))
            p.drawPolygon(QPolygonF([QPointF(*v) for v in (
                (0, -r), (q, -q), (r * .7, 0), (q, q), (0, r), (-q, q), (-r * .7, 0), (-q, -q))]))
    p.end()
    return pix


class Mote:
    """Una luz que recorre un camino, o que se enciende y se apaga en un punto."""

    def __init__(self, points, turns: int, start: float, pix: QPixmap, size: float, light: float,
                 lean: bool = False, rest: float = 0.0, spin: int = 0):
        self.points = points
        self.speed, self.start = turns / LOOP, start
        self.pix, self.size, self.light, self.lean = pix, size, light, lean
        self.spin = spin                                       # vueltas sobre sí mismo en cada recorrido
        self.rest = rest                                       # parte de la vuelta en que no se ve
        self.marks = [0.0]
        for a, b in zip(points, points[1:]):
            self.marks.append(self.marks[-1] + math.dist(a, b))

    def now(self, t: float):
        """(x, y, giro, luz) en ese momento, o None si está apagado."""
        u = (t * self.speed + self.start) % 1 / (1 - self.rest)
        if u >= 1:
            return None
        light = self.light * math.sin(math.pi * u) ** .8
        if light < .02:
            return None
        if len(self.points) == 1:
            return *self.points[0], 0.0, light
        far = u * self.marks[-1]
        i = next((i for i in range(1, len(self.marks) - 1) if self.marks[i] > far), len(self.marks) - 1)
        a, b = self.points[i - 1], self.points[i]
        k = (far - self.marks[i - 1]) / ((self.marks[i] - self.marks[i - 1]) or 1)
        turn = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) if self.lean else 360 * self.spin * (u + self.start)
        return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, turn, light

    def area(self, now) -> QRect:
        w = h = self.size / 2 + 1
        if self.lean:                                          # el rectángulo justo del trazo inclinado
            a = math.radians(now[2])
            w, h = (self.size / 2 * abs(v) + THIN / 2 + 1 for v in (math.cos(a), math.sin(a)))
        return QRectF(now[0] - w, now[1] - h, 2 * w, 2 * h).toAlignedRect()


class Sweep:
    """El barrido del shiny: una banda de luz a 20° que cruza el panel una vez por bucle.

    Se pinta en escalones de STEP de alto, todos con el mismo dibujo: entera sería mucho más cara."""
    WIDE, TURN, STEP = 64, .3, 40        # ancho, parte del bucle que dura y alto de cada escalón

    def __init__(self, w: float, h: float, color: str, light: float, ratio: float):
        self.w, self.h = w, h
        lean = self.STEP * theme.CUT
        self.tile = pix = QPixmap(math.ceil((self.WIDE + lean) * ratio), round(self.STEP * ratio))
        pix.setDevicePixelRatio(ratio)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        cos, sin = math.cos(math.radians(20)), math.sin(math.radians(20))
        g = QLinearGradient(lean, 0, lean + self.WIDE * cos * cos, self.WIDE * cos * sin)
        for at, much in ((0, 0), (.55, .45), (.8, 1), (1, 0)):
            g.setColorAt(at, _c(color, light * much))
        p.fillRect(QRectF(0, 0, self.WIDE + lean, self.STEP), g)
        p.end()

    def spots(self, t: float) -> list[QPointF]:
        """Dónde va ahora cada escalón."""
        u = t % LOOP / LOOP / self.TURN
        if u >= 1:
            return []
        x = -self.WIDE + (self.w + self.h * theme.CUT + self.WIDE) * u
        return [QPointF(round(x - (i + 1) * self.STEP * theme.CUT), i * self.STEP)
                for i in range(math.ceil(self.h / self.STEP))]

    def region(self, t: float) -> QRegion:
        out, size = QRegion(), self.tile.deviceIndependentSize()
        for at in self.spots(t):
            out += QRectF(at, size).toAlignedRect()
        return out & QRect(0, 0, math.ceil(self.w), math.ceil(self.h))

    def paint(self, p: QPainter, t: float):
        for at in self.spots(t):
            p.drawPixmap(at, self.tile)


class Scene:
    """El fondo de un diseño a un tamaño: lo quieto (lo pone panel_designs) y lo que se mueve."""

    def __init__(self, pix: QPixmap | None = None):
        self.pix = pix
        self.motes: list[Mote] = []
        self.sweep: Sweep | None = None

    def region(self, t: float) -> QRegion:
        """Lo que ocupa ahora mismo lo que se mueve."""
        out = self.sweep.region(t) if self.sweep else QRegion()
        for m in self.motes:
            now = m.now(t)
            if now:
                out += m.area(now)
        return out

    def paint(self, p: QPainter, t: float):
        if self.sweep:
            self.sweep.paint(p, t)
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        base = p.transform()
        for m in self.motes:
            now = m.now(t)
            if not now:
                continue
            x, y, turn, light = now
            p.setOpacity(light)
            if turn:
                p.translate(x, y)
                p.rotate(turn)
                x = y = 0
            s, h = m.size, THIN if m.lean else m.size
            p.drawPixmap(QRectF(x - s / 2, y - h / 2, s, h), m.pix, QRectF(m.pix.rect()))
            if turn:
                p.setTransform(base)
        p.restore()


def _bits(f: Frame, st: dict, ratio: float, few: bool) -> list[Mote]:
    """Las luces que pide el estilo en «vida». `few`: encima de una imagen, la mitad y más tenues."""
    out = []
    for n, v in enumerate(st.get("vida", ())):
        rng = random.Random(97 * n + 5)
        size, count = v["tam"], max(1, v["n"] // (2 if few else 1))
        pix = _sprite(v["forma"], size, v.get("color", st["luz"]), v.get("centro", "#FFFFFF"), ratio)
        light = v.get("luz", .8) * (.6 if few else 1)
        for i in range(count):
            if v["ruta"] == "lineas":
                pts = f.lines[i % len(f.lines)]
            elif v["ruta"] == "puntos":
                pts = [f.points[i * len(f.points) // count % len(f.points)]]
            else:                                              # «sube» o «baja»: deriva por todo el panel
                x, y, far = rng.uniform(.02, 1.1), rng.uniform(.25, 1.05), rng.uniform(.22, .4)
                a, sway = rng.random() * 6.28, rng.uniform(.01, .03)
                pts = [f.at(x + sway * math.sin(a + k * .7), y - far * k / 12) for k in range(13)]
                if v["ruta"] == "baja":
                    pts.reverse()
            out.append(Mote(pts, v.get("vueltas", 2), (i + rng.random() * .6) / count, pix, size,
                            light * rng.uniform(.75, 1), v["forma"] == "trazo", v.get("pausa", 0), v.get("giro", 0)))
    return out


def draw(p: QPainter, w: float, h: float, st: dict) -> Frame:
    """Pinta lo quieto y devuelve por dónde se puede mover la luz."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    shift = 0.0
    if w < NARROW:                                             # plegado: un trozo del panel, no el panel apretado
        shift = (SLICE - w) * .5
        p.translate(-shift, 0)
        w = SLICE
    f = Frame(w, h)
    cut = h * theme.CUT / 2
    a, b, c = st["fondo"]
    g = QLinearGradient(QPointF(w * .5 + cut * .5, 0), QPointF(w * .5 - cut * .5, h))
    g.setColorAt(0, QColor(a))
    g.setColorAt(.45, QColor(b))
    g.setColorAt(1, QColor(c))
    p.fillRect(QRectF(0, 0, w, h), g)
    MOTIFS[st["motivo"]](p, f, st)
    p.restore()
    return f


def movers(scene: Scene, f: Frame, w: float, h: float, st: dict, ratio: float, few: bool):
    if w < NARROW:
        return                                                 # plegado no se mueve nada
    scene.motes = _bits(f, st, ratio, few)
    if st.get("barrido"):
        scene.sweep = Sweep(w, h, st["barrido"], .3 if few else .5, ratio)
