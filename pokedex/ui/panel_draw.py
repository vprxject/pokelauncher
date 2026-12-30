"""Piezas que pinta el panel de locke: llamas, medallas, Pokémon, avisos y textos.

Los colores significan lo mismo que en el resto del launcher (ver theme.py). El estado de un
Pokémon se distingue también por la forma: en pie, tumbado (debilitado) o en gris (caído).
"""
from __future__ import annotations

import functools
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF)

from ..panel.state import ALIVE, FAINTED, FALLEN
from . import icons, theme
from .sprites import SpriteCache

LEFT = Qt.AlignLeft | Qt.AlignVCenter
RIGHT = Qt.AlignRight | Qt.AlignVCenter


def pen(color: str, width: float) -> QPen:
    return QPen(QColor(color), width, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin)


def poly(p: QPainter, points, fill: str | None = None, line: str | None = None, width: float = 2):
    p.setPen(pen(line, width) if line else Qt.NoPen)
    p.setBrush(QColor(fill) if fill else Qt.NoBrush)
    p.drawPolygon(points if isinstance(points, QPolygonF)
                  else QPolygonF([QPointF(*q) for q in points]))


def width(text: str, font: QFont) -> float:
    return QFontMetricsF(font).horizontalAdvance(text)


def text(p: QPainter, x: float, y: float, w: float, h: float, value: str, font: QFont,
         color: str = theme.TEXT, align=LEFT):
    if w <= 0:
        return
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(QRectF(x, y, w, h), align,
               QFontMetricsF(font).elidedText(value, Qt.ElideRight, w + 1))


def icon(p: QPainter, name: str, x: float, y: float, size: int = 18, color: str = theme.MUTED):
    pix = icons.pixmap(name, color, size)
    p.drawPixmap(QRectF(x, y, size, size), pix, QRectF(pix.rect()))


def undo_icon(p: QPainter, x: float, cy: float, color: str):
    p.setPen(QPen(QColor(color), 1.9, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(x + 3, cy - 5, 13, 11), -90 * 16, 180 * 16)
    p.drawLine(QPointF(x + 3, cy - 5), QPointF(x + 9.5, cy - 5))
    p.drawLine(QPointF(x + 4, cy + 6), QPointF(x + 9.5, cy + 6))
    p.drawPolyline([QPointF(x + 6.5, cy - 9), QPointF(x + 2.5, cy - 5), QPointF(x + 6.5, cy - 1)])


def cross(p: QPainter, x: float, y: float, s: float, color: str = theme.DANGER, w: float = 2.2):
    p.setPen(pen(color, w))
    p.drawLine(QPointF(x, y), QPointF(x + s, y + s))
    p.drawLine(QPointF(x + s, y), QPointF(x, y + s))


def warn(p: QPainter, x: float, y: float, s: float):
    poly(p, [(x + s / 2, y), (x + s, y + s * .9), (x, y + s * .9)], None, theme.WARN, 1.8)
    p.setPen(QPen(QColor(theme.WARN), 1.8, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x + s / 2, y + s * .34), QPointF(x + s / 2, y + s * .56))
    p.drawPoint(QPointF(x + s / 2, y + s * .74))


def button(p: QPainter, r: QRectF, label: str, kind: str = "", hover: bool = False, px: int = 14):
    """kind: "" (normal), "danger" (quita algo: contorno) o "primary"."""
    if kind == "danger":
        p.setPen(QPen(QColor(theme.DANGER), 2))
        p.setBrush(QColor(theme.tint(theme.DANGER)) if hover else Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), theme.RADIUS, theme.RADIUS)
        ink = theme.DANGER
    else:
        fill = {True: theme.ACCENT_HOVER, False: theme.ACCENT} if kind == "primary" else \
            {True: theme.BORDER_STRONG, False: theme.SURFACE_4}
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fill[hover]))
        p.drawRoundedRect(r, theme.RADIUS, theme.RADIUS)
        ink = theme.ON_ACCENT if kind == "primary" else theme.TEXT
    if label == "✕":
        cross(p, r.center().x() - 5, r.center().y() - 5, 10, ink)
        return
    text(p, r.x(), r.y(), r.width(), r.height() - 1, label, theme.text_font(px, 600), ink,
         Qt.AlignCenter)


# --- vidas ------------------------------------------------------------------------------------
def _burning(t: float, n: int) -> QPainterPath:
    """La llama en el segundo `t`: la base quieta, y ondas que suben hasta la punta. Cada `n`, a su aire.

    Las cuentas son vueltas enteras cada 12 s, como el fondo: así tampoco salta."""
    path = icons.flame_path()
    b, w = path.boundingRect(), 2 * math.pi * t / 12
    tall = 1 + .06 * math.sin(w * 17 + n * 2.1) + .04 * math.sin(w * 29 + n * 1.3)
    for i in range(path.elementCount()):
        e = path.elementAt(i)
        up = (b.bottom() - e.y) / b.height()                 # 0 en la base, 1 en la punta
        push = 7.5 * math.sin(w * 13 - up * 2.6 + n * 1.7) + 3.5 * math.sin(w * 31 - up * 5 + n * 2.9)
        path.setElementPositionAt(i, e.x + push * up ** 1.7, b.bottom() - (b.bottom() - e.y) * (1 + (tall - 1) * up))
    return path


def flame(p: QPainter, x: float, y: float, h: float, on: bool, color: str = theme.LIVE,
          back: str = theme.SURFACE, scale: float = 1.0, t: float | None = None, n: int = 0):
    """Una vida. Perdida: solo el contorno, cortado en diagonal. Con `t`, arde; sin él, quieta."""
    path = icons.flame_path()
    b = path.boundingRect()
    k = h / b.height()
    p.save()
    p.translate(x + b.width() * k * (1 - scale) / 2, y + h * (1 - scale))
    p.scale(k * scale, k * scale)
    p.translate(-b.x(), -b.y())
    if on:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPath(path if t is None else _burning(t, n))
    else:
        a, z = QPointF(b.right() + 4, b.y() + 8), QPointF(b.x() - 4, b.bottom() - 8)
        p.setBrush(Qt.NoBrush)
        p.setPen(pen(theme.BORDER_STRONG, 1.8 / k))
        p.drawPath(path)
        p.setPen(pen(back, 6 / k))
        p.drawLine(a, z)
        p.setPen(pen(theme.BORDER_STRONG, 2 / k))
        p.drawLine(a, z)
    p.restore()


def flame_w(h: float) -> float:
    b = icons.flame_path().boundingRect()
    return b.width() * h / b.height()


# --- medallas ---------------------------------------------------------------------------------
def _ngon(n: int, r: float = 1, turn: float = -90, inner: float | None = None):
    m = n * 2 if inner else n
    out = []
    for i in range(m):
        a, q = math.radians(turn + 360 * i / m), inner if inner and i % 2 else r
        out.append((q * math.cos(a), q * math.sin(a)))
    return out


# Formas propias, sin relación con las medallas oficiales
MEDALS = [
    _ngon(6), [(0, -1), (.8, 0), (0, 1), (-.8, 0)],
    [(-.85, -.9), (.85, -.9), (.85, .15), (0, 1), (-.85, .15)], _ngon(8, 1, -90, .62),
    [(-.35, -1), (1, -1), (.35, 1), (-1, 1)], _ngon(3, 1.08),
    [(-.33, -1), (.33, -1), (.33, -.33), (1, -.33), (1, .33), (.33, .33), (.33, 1), (-.33, 1),
     (-.33, .33), (-1, .33), (-1, -.33), (-.33, -.33)],
    _ngon(5, 1, -90, .5), _ngon(8, 1, -67.5),
    [(-.9, -.6), (0, -1), (.9, -.6), (.9, .6), (0, 1), (-.9, .6)]]
MEDAL_COLORS = ["#8A8FB0", "#4C86D9", "#C9A227", "#4FA36B", "#B5539A", "#D2643C", "#2FA0A6",
                "#7C62C8", "#BF5230", "#3F8347"]


def medal(p: QPainter, cx: float, cy: float, r: float, i: int, state: str,
          image: QPixmap | None = None):
    """state: "si" (conseguida), "sig" (la siguiente) o "no"."""
    if image is not None:
        p.save()
        p.setOpacity(1 if state == "si" else .28)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        k = 2 * r * 1.1 / max(image.width(), image.height())
        w, h = image.width() * k, image.height() * k
        p.drawPixmap(QRectF(cx - w / 2, cy - h / 2, w, h), image, QRectF(image.rect()))
        p.restore()
        return
    shape = MEDALS[i % len(MEDALS)]
    pts = [(cx + a * r, cy + b * r) for a, b in shape]
    if state == "sig":
        poly(p, pts, None, theme.TEXT, 2.4)
    elif state == "no":
        poly(p, [(cx + a * r * .8, cy + b * r * .8) for a, b in shape], None, theme.BORDER_STRONG, 1.4)
    else:
        color = MEDAL_COLORS[i % len(MEDAL_COLORS)]
        poly(p, pts, color)
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(*q) for q in pts]))
        path.closeSubpath()
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        d = r * theme.CUT * 2
        poly(p, [(cx - r * 1.2, cy - r * 1.2), (cx + d * .45, cy - r * 1.2),
                 (cx - d * .75, cy + r * 1.2), (cx - r * 1.2, cy + r * 1.2)],
             theme.mix(color, "#FFFFFF", .32))
        p.restore()


# --- Pokémon ----------------------------------------------------------------------------------
def _gray(pix: QPixmap) -> QPixmap:
    img = pix.toImage().convertToFormat(QImage.Format_ARGB32)
    gray = img.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_ARGB32)
    p = QPainter(gray)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, img)
    p.end()
    return QPixmap.fromImage(gray)


@functools.lru_cache(maxsize=96)
def _ready(dex: int, shiny: bool, look: str, px: int) -> QPixmap | None:
    """`look`: "" (tal cual), "gris" o "luz" (solo la silueta, en blanco)."""
    pix = SpriteCache.get().mem.get(f"{dex}{'-shiny' if shiny else ''}")
    if pix is None:
        return None
    small = pix.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if look == "luz":
        p = QPainter(small)
        p.setCompositionMode(QPainter.CompositionMode_SourceIn)
        p.fillRect(small.rect(), QColor(theme.TEXT))
        p.end()
    return _gray(small) if look == "gris" else small


def sprite(p: QPainter, x: float, y: float, s: float, dex: int, shiny: bool, name: str,
           state: str = ALIVE, light: float = 0.0):
    """`light`: cuánto se le ve como silueta de luz (0 a 1)."""
    pix = None
    if dex and SpriteCache.get().pixmap(dex, shiny) is not None:
        px = max(1, round(s * p.device().devicePixelRatioF()))
        pix = _ready(dex, shiny, "gris" if state == FALLEN else "", px)
    p.save()
    p.translate(x + s / 2, y + s / 2)
    if state != ALIVE:
        p.setOpacity(.5)
    if state == FAINTED:
        p.rotate(90)
    if pix is None:                              # sin imagen: rombo con la inicial
        poly(p, [(0, -s * .4), (s * .4, 0), (0, s * .4), (-s * .4, 0)], theme.SURFACE_4)
        text(p, -s / 2, -s / 2, s, s, (name or "?")[:1].upper(),
             theme.display_font(max(8, int(s * .32))), theme.TEXT, Qt.AlignCenter)
    else:
        k = s / max(pix.width(), pix.height())
        w, h = pix.width() * k, pix.height() * k
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(QRectF(-w / 2, -h / 2, w, h), pix, QRectF(pix.rect()))
        if light > 0:
            p.setOpacity(light)
            white = _ready(dex, shiny, "luz", px)
            p.drawPixmap(QRectF(-w / 2, -h / 2, w, h), white, QRectF(white.rect()))
    p.restore()


def forget_missing():
    """Una imagen acaba de llegar: lo que se guardó como «no hay» ya no vale."""
    _ready.cache_clear()
