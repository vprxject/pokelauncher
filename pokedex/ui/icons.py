"""Iconos de línea dibujados con QPainter (sin depender de emojis ni de archivos).

Se dibujan sobre una rejilla de 24×24 y se escalan. `icon(nombre, color)` devuelve un
QIcon; `pixmap(nombre, color, tamaño)` un QPixmap.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from . import theme

_cache: dict[tuple, QPixmap] = {}


def _pen(p: QPainter, color: QColor, width: float = 1.9):
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
    p.setBrush(Qt.NoBrush)


def _draw(name: str, p: QPainter, c: QColor):
    _pen(p, c)
    if name == "library":
        for x, y in ((4, 4), (13, 4), (4, 13), (13, 13)):
            p.drawRoundedRect(QRectF(x, y, 7, 7), 1, 1)
    elif name == "dice":
        p.drawRoundedRect(QRectF(4, 4, 16, 16), 1, 1)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        for x, y in ((8.5, 8.5), (12, 12), (15.5, 15.5)):
            p.drawEllipse(QPointF(x, y), 1.5, 1.5)
    elif name == "sparkle":
        def star(cx, cy, r, w):
            path = QPainterPath(QPointF(cx, cy - r))
            path.quadTo(cx + w, cy - w, cx + r, cy)
            path.quadTo(cx + w, cy + w, cx, cy + r)
            path.quadTo(cx - w, cy + w, cx - r, cy)
            path.quadTo(cx - w, cy - w, cx, cy - r)
            p.drawPath(path)
        star(10, 13, 7.5, 1.2)
        star(18, 6, 3.2, 0.6)
    elif name == "swords":
        p.drawLine(QPointF(5, 5), QPointF(16.5, 16.5))
        p.drawLine(QPointF(19, 5), QPointF(7.5, 16.5))
        p.drawLine(QPointF(13.5, 19.5), QPointF(19.5, 13.5))
        p.drawLine(QPointF(4.5, 13.5), QPointF(10.5, 19.5))
        p.drawLine(QPointF(17.5, 17.5), QPointF(20, 20))
        p.drawLine(QPointF(6.5, 17.5), QPointF(4, 20))
    elif name == "gear":                             # tres deslizadores
        for y, x in ((6, 9), (12, 16), (18, 10)):
            p.drawLine(QPointF(4, y), QPointF(x - 2.6, y))
            p.drawLine(QPointF(x + 2.6, y), QPointF(20, y))
            p.drawEllipse(QPointF(x, y), 2.4, 2.4)
    elif name == "play":
        p.setBrush(c)
        path = QPainterPath(QPointF(8, 5.5))
        path.lineTo(19, 12)
        path.lineTo(8, 18.5)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "copy":
        p.drawRoundedRect(QRectF(8, 8, 12, 12), 1, 1)
        path = QPainterPath(QPointF(16, 5.5))
        path.lineTo(16, 5)
        path.quadTo(16, 4, 15, 4)
        path.lineTo(5, 4)
        path.quadTo(4, 4, 4, 5)
        path.lineTo(4, 15)
        path.quadTo(4, 16, 5, 16)
        path.lineTo(5.5, 16)
        p.drawPath(path)
    elif name == "refresh":
        p.drawArc(QRectF(4.5, 4.5, 15, 15), 60 * 16, 290 * 16)
        path = QPainterPath(QPointF(19.5, 4))
        path.lineTo(19.5, 9)
        path.lineTo(14.5, 9)
        p.drawPath(path)
    elif name == "search":
        p.drawEllipse(QPointF(10.5, 10.5), 6, 6)
        p.drawLine(QPointF(15, 15), QPointF(20, 20))
    elif name == "folder":
        path = QPainterPath(QPointF(3.5, 7))
        path.quadTo(3.5, 5, 5.5, 5)
        path.lineTo(9.5, 5)
        path.lineTo(11.5, 7.5)
        path.lineTo(18.5, 7.5)
        path.quadTo(20.5, 7.5, 20.5, 9.5)
        path.lineTo(20.5, 17)
        path.quadTo(20.5, 19, 18.5, 19)
        path.lineTo(5.5, 19)
        path.quadTo(3.5, 19, 3.5, 17)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "check":
        path = QPainterPath(QPointF(5, 12.5))
        path.lineTo(10, 17)
        path.lineTo(19, 7)
        p.drawPath(path)
    elif name == "x":
        p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5))
        p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))
    elif name == "plus":
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "chevron-down":
        path = QPainterPath(QPointF(7, 10))
        path.lineTo(12, 15)
        path.lineTo(17, 10)
        p.drawPath(path)
    elif name == "chevron-right":
        path = QPainterPath(QPointF(10, 7))
        path.lineTo(15, 12)
        path.lineTo(10, 17)
        p.drawPath(path)
    elif name == "chevron-left":
        path = QPainterPath(QPointF(14, 7))
        path.lineTo(9, 12)
        path.lineTo(14, 17)
        p.drawPath(path)
    elif name == "more":
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        for x in (6, 12, 18):
            p.drawEllipse(QPointF(x, 12), 1.7, 1.7)
    elif name == "network":
        p.drawEllipse(QPointF(12, 5.5), 2.3, 2.3)
        p.drawEllipse(QPointF(5.5, 18), 2.3, 2.3)
        p.drawEllipse(QPointF(18.5, 18), 2.3, 2.3)
        p.drawLine(QPointF(11, 7.6), QPointF(6.6, 15.9))
        p.drawLine(QPointF(13, 7.6), QPointF(17.4, 15.9))
        p.drawLine(QPointF(7.8, 18), QPointF(16.2, 18))
    elif name == "users":
        p.drawEllipse(QPointF(9, 8.5), 3.2, 3.2)
        path = QPainterPath(QPointF(3.5, 19))
        path.cubicTo(3.5, 14.5, 14.5, 14.5, 14.5, 19)
        p.drawPath(path)
        p.drawArc(QRectF(13.2, 5.3, 6.4, 6.4), -100 * 16, 200 * 16)
        path2 = QPainterPath(QPointF(16.5, 14.3))
        path2.cubicTo(19, 14.6, 20.5, 16.4, 20.5, 19)
        p.drawPath(path2)
    elif name == "broadcast":
        p.setBrush(c)
        p.drawEllipse(QPointF(12, 12), 1.8, 1.8)
        p.setBrush(Qt.NoBrush)
        for r in (5, 8.5):
            p.drawArc(QRectF(12 - r, 12 - r, 2 * r, 2 * r), 35 * 16, 110 * 16)
            p.drawArc(QRectF(12 - r, 12 - r, 2 * r, 2 * r), 215 * 16, 110 * 16)
    elif name == "archive":
        p.drawRoundedRect(QRectF(3.5, 4.5, 17, 4.5), 1, 1)
        path = QPainterPath(QPointF(5, 9))
        path.lineTo(5, 18)
        path.quadTo(5, 19.5, 6.5, 19.5)
        path.lineTo(17.5, 19.5)
        path.quadTo(19, 19.5, 19, 18)
        path.lineTo(19, 9)
        p.drawPath(path)
        p.drawLine(QPointF(10, 13), QPointF(14, 13))
    elif name == "history":
        p.drawArc(QRectF(4, 4, 16, 16), 150 * 16, -300 * 16)
        path = QPainterPath(QPointF(3.5, 6.5))
        path.lineTo(4.3, 10.5)
        path.lineTo(8.3, 9.7)
        p.drawPath(path)
        path2 = QPainterPath(QPointF(12, 8))
        path2.lineTo(12, 12)
        path2.lineTo(15, 14)
        p.drawPath(path2)
    elif name == "trash":
        p.drawLine(QPointF(4.5, 7), QPointF(19.5, 7))
        p.drawLine(QPointF(9.5, 7), QPointF(10, 4.5))
        p.drawLine(QPointF(10, 4.5), QPointF(14, 4.5))
        p.drawLine(QPointF(14, 4.5), QPointF(14.5, 7))
        path = QPainterPath(QPointF(6.5, 7))
        path.lineTo(7.5, 19.5)
        path.lineTo(16.5, 19.5)
        path.lineTo(17.5, 7)
        p.drawPath(path)
    elif name == "terminal":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 1, 1)
        path = QPainterPath(QPointF(7.5, 10))
        path.lineTo(10, 12)
        path.lineTo(7.5, 14)
        p.drawPath(path)
        p.drawLine(QPointF(12, 14.5), QPointF(16, 14.5))
    elif name == "lock":
        p.drawRoundedRect(QRectF(5, 10.5, 14, 9.5), 1, 1)
        p.drawArc(QRectF(8, 4, 8, 10), 0, 180 * 16)
        p.drawLine(QPointF(8, 9), QPointF(8, 10.5))
        p.drawLine(QPointF(16, 9), QPointF(16, 10.5))
    elif name == "info":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawLine(QPointF(12, 11), QPointF(12, 16.5))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(12, 7.8), 1.2, 1.2)
    elif name == "warn":
        path = QPainterPath(QPointF(12, 4))
        path.lineTo(20.5, 19)
        path.lineTo(3.5, 19)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(12, 9.5), QPointF(12, 13.5))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(12, 16.3), 1.1, 1.1)
    elif name == "external":
        path = QPainterPath(QPointF(11, 5))
        path.lineTo(6, 5)
        path.quadTo(4.5, 5, 4.5, 6.5)
        path.lineTo(4.5, 18)
        path.quadTo(4.5, 19.5, 6, 19.5)
        path.lineTo(17.5, 19.5)
        path.quadTo(19, 19.5, 19, 18)
        path.lineTo(19, 13)
        p.drawPath(path)
        p.drawLine(QPointF(12, 12), QPointF(19.5, 4.5))
        p.drawLine(QPointF(14.5, 4.5), QPointF(19.5, 4.5))
        p.drawLine(QPointF(19.5, 4.5), QPointF(19.5, 9.5))
    elif name == "download":
        p.drawLine(QPointF(12, 4), QPointF(12, 14.5))
        p.drawLine(QPointF(7.5, 10.5), QPointF(12, 15))
        p.drawLine(QPointF(16.5, 10.5), QPointF(12, 15))
        path = QPainterPath(QPointF(4.5, 14.5))
        path.lineTo(4.5, 18)
        path.quadTo(4.5, 19.5, 6, 19.5)
        path.lineTo(18, 19.5)
        path.quadTo(19.5, 19.5, 19.5, 18)
        path.lineTo(19.5, 14.5)
        p.drawPath(path)
    elif name == "stop":
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 1, 1)
    elif name == "key":
        p.drawEllipse(QPointF(8, 15.5), 4, 4)
        p.drawLine(QPointF(10.8, 12.7), QPointF(19, 4.5))
        p.drawLine(QPointF(16, 7.5), QPointF(18.5, 10))
        p.drawLine(QPointF(13.8, 9.7), QPointF(15.8, 11.7))
    elif name == "save":
        p.drawRoundedRect(QRectF(4.5, 4.5, 15, 15), 1, 1)
        p.drawRect(QRectF(8, 4.5, 7, 4.5))
        p.drawRoundedRect(QRectF(7.5, 13, 9, 6.5), 1, 1)
    elif name == "wheel":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        for i in range(4):
            ang = math.pi / 4 * i
            dx, dy = 8.5 * math.cos(ang), 8.5 * math.sin(ang)
            p.drawLine(QPointF(12 - dx, 12 - dy), QPointF(12 + dx, 12 + dy))
        p.setBrush(c)
        p.drawEllipse(QPointF(12, 12), 2.2, 2.2)
    elif name in ("sound", "mute"):
        path = QPainterPath(QPointF(4, 9.5))
        for x, y in ((7.5, 9.5), (12, 5.5), (12, 18.5), (7.5, 14.5), (4, 14.5)):
            path.lineTo(x, y)
        path.closeSubpath()
        p.drawPath(path)
        if name == "sound":
            p.drawArc(QRectF(11, 8.5, 6, 7), -60 * 16, 120 * 16)
            p.drawArc(QRectF(10, 5, 11, 14), -60 * 16, 120 * 16)
        else:
            p.drawLine(QPointF(15.5, 9.5), QPointF(20.5, 14.5))
            p.drawLine(QPointF(20.5, 9.5), QPointF(15.5, 14.5))
    elif name == "pencil":
        path = QPainterPath(QPointF(5, 19))
        path.lineTo(5.6, 15.4)
        path.lineTo(15.8, 5.2)
        path.quadTo(17, 4, 18.2, 5.2)
        path.lineTo(18.8, 5.8)
        path.quadTo(20, 7, 18.8, 8.2)
        path.lineTo(8.6, 18.4)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(14, 7), QPointF(17, 10))
    elif name == "question":
        path = QPainterPath(QPointF(7.5, 8.5))
        path.cubicTo(7.5, 2.8, 16.5, 2.8, 16.5, 8.5)
        path.cubicTo(16.5, 12, 12, 11.5, 12, 15.5)
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRect(QRectF(10.7, 18.4, 2.6, 2.6))
    else:                                            # desconocido: un punto
        p.drawEllipse(QPointF(12, 12), 3, 3)


def pixmap(name: str, color: str = theme.TEXT, size: int = 18, ratio: float = 2.0) -> QPixmap:
    key = (name, color, size, ratio)
    if key not in _cache:
        px = int(size * ratio)
        pix = QPixmap(px, px)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(px / 24, px / 24)
        _draw(name, p, QColor(color))
        p.end()
        pix.setDevicePixelRatio(ratio)
        _cache[key] = pix
    return _cache[key]


def icon(name: str, color: str = theme.TEXT, size: int = 18, active: str | None = None,
         disabled: str | None = None) -> QIcon:
    """QIcon con variantes: normal, `active` (seleccionado/checked) y `disabled`."""
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(name, active or color, size), QIcon.Normal, QIcon.On)
    ic.addPixmap(pixmap(name, active or color, size), QIcon.Active, QIcon.Off)
    ic.addPixmap(pixmap(name, active or color, size), QIcon.Active, QIcon.On)
    dis = pixmap(name, disabled or theme.FAINT, size)
    ic.addPixmap(dis, QIcon.Disabled, QIcon.Off)
    ic.addPixmap(dis, QIcon.Disabled, QIcon.On)
    return ic


def logo_pixmap(size: int = 64) -> QPixmap:
    """La V de V Project, tal cual viene en su kit (sin deformar, girar ni recolorear)."""
    key = ("logo", "", size, 2.0)
    if key not in _cache:
        pix = QPixmap(size * 2, size * 2)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        # La V ocupa de 24 a 232 a lo ancho del lienzo de 256: se quita ese aire, que ya lo
        # pone quien la coloca.
        k = size * 2 / 208
        p.scale(k, k)
        p.translate(-24, -28)
        p.setBrush(QColor(theme.ACCENT))
        p.drawPath(_path(((24, 40), (80, 40), (128, 172), (176, 40), (232, 40), (150, 224),
                          (106, 224))))
        p.setBrush(QColor(theme.LIVE))
        p.drawPath(flame_path())
        p.end()
        pix.setDevicePixelRatio(2.0)
        _cache[key] = pix
    return _cache[key]


def _path(points) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for pt in points[1:]:
        path.lineTo(*pt)
    path.closeSubpath()
    return path


def flame_path() -> QPainterPath:
    """La llama del logo, en las coordenadas del kit (de 112 a 144 × de 56 a 126)."""
    f = QPainterPath(QPointF(128, 56))
    for c in ((133, 72, 144, 84, 144, 104), (144, 117, 137, 126, 128, 126),
              (119, 126, 112, 117, 112, 104), (112, 94, 117, 88, 120, 80),
              (122, 87, 124, 90, 126, 92), (124, 80, 124, 67, 128, 56)):
        f.cubicTo(*c)
    f.closeSubpath()
    return f
