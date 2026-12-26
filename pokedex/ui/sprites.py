"""Imágenes de Pokémon para la ruleta.

Se descargan la primera vez de PokeAPI (renders de Pokémon HOME) y se guardan en
data/sprites/. No van en el repositorio. Mientras no hay imagen (o sin internet) se usa
un círculo con la inicial del nombre.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QRectF, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from ..config import DATA_DIR
from . import theme

BASE = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/"
CACHE = DATA_DIR / "sprites"


def _urls(dex: int, shiny: bool) -> list[str]:
    s = "shiny/" if shiny else ""
    return [f"{BASE}other/home/{s}{dex}.png", f"{BASE}{s}{dex}.png"]


def _key(dex: int, shiny: bool) -> str:
    return f"{dex}{'-shiny' if shiny else ''}"


class SpriteCache(QObject):
    loaded = Signal(str)          # clave del sprite que acaba de llegar

    _instance: "SpriteCache | None" = None

    @classmethod
    def get(cls) -> "SpriteCache":
        if cls._instance is None:
            cls._instance = SpriteCache()
        return cls._instance

    def __init__(self):
        super().__init__()
        self.net = QNetworkAccessManager(self)
        self.mem: dict[str, QPixmap] = {}
        self.pending: set[str] = set()
        self.failed: set[str] = set()

    def pixmap(self, dex: int, shiny: bool = False) -> QPixmap | None:
        """El sprite si ya está; si no, lo pide y devuelve None (llegará con `loaded`)."""
        key = _key(dex, shiny)
        if key in self.mem:
            return self.mem[key]
        path = CACHE / f"{key}.png"
        if path.exists():
            pix = QPixmap(str(path))
            if not pix.isNull():
                self.mem[key] = pix
                return pix
        if key not in self.pending and key not in self.failed:
            self.pending.add(key)
            self._request(key, _urls(dex, shiny))
        return None

    def _request(self, key: str, urls: list[str]):
        if not urls:
            self.pending.discard(key)
            self.failed.add(key)
            return
        req = QNetworkRequest(QUrl(urls[0]))
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                         QNetworkRequest.NoLessSafeRedirectPolicy)
        req.setTransferTimeout(15000)
        reply = self.net.get(req)
        reply.finished.connect(lambda: self._done(key, urls, reply))

    def _done(self, key: str, urls: list[str], reply: QNetworkReply):
        data = bytes(reply.readAll()) if reply.error() == QNetworkReply.NoError else b""
        reply.deleteLater()
        img = QImage()
        if data and img.loadFromData(data):
            img = trim(img)
            pix = QPixmap.fromImage(img)
            try:
                CACHE.mkdir(parents=True, exist_ok=True)
                img.save(str(CACHE / f"{key}.png"), "PNG")
            except OSError:
                pass
            self.pending.discard(key)
            self.mem[key] = pix
            self.loaded.emit(key)
        else:
            self._request(key, urls[1:])


def trim(img: QImage, pad: float = 0.04) -> QImage:
    """Recorta el margen transparente (las imágenes de HOME traen mucho aire) y deja la
    imagen cuadrada y centrada. Se mira una copia pequeña para que sea rápido."""
    img = img.convertToFormat(QImage.Format_ARGB32)
    small = img.scaled(96, 96, Qt.KeepAspectRatio, Qt.FastTransformation)
    w, h = small.width(), small.height()
    xs, ys = [], []
    for y in range(h):
        for x in range(w):
            if small.pixelColor(x, y).alpha() > 24:
                xs.append(x)
                ys.append(y)
    if not xs:
        return img
    sx, sy = img.width() / w, img.height() / h
    x0, x1 = int(min(xs) * sx), int((max(xs) + 1) * sx)
    y0, y1 = int(min(ys) * sy), int((max(ys) + 1) * sy)
    side = int(max(x1 - x0, y1 - y0) * (1 + 2 * pad))
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    out = QImage(side, side, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawImage(side // 2 - (cx - x0) - (x0 - x0), side // 2 - (cy - y0), img.copy(x0, y0, x1 - x0, y1 - y0))
    p.end()
    return out


def placeholder(name: str, size: int = 64, color: str = theme.SURFACE_4) -> QPixmap:
    """Círculo con la inicial: se usa mientras no hay imagen."""
    ratio = 2.0
    pix = QPixmap(int(size * ratio), int(size * ratio))
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(ratio, ratio)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(size * 0.1, size * 0.1, size * 0.8, size * 0.8))
    p.setFont(theme.text_font(int(size * 0.38), 700))
    p.setPen(QColor(theme.TEXT))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (name or "?")[:1].upper())
    p.end()
    pix.setDevicePixelRatio(ratio)
    return pix


def sprite_or_placeholder(dex: int, shiny: bool, name: str, size: int = 64) -> QPixmap:
    pix = SpriteCache.get().pixmap(dex, shiny)
    return pix if pix is not None else placeholder(name, size)
