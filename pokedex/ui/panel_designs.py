"""Los fondos de los diseños del panel (ver panel/designs.py).

Debajo va el fondo pintado del juego (panel_styles.py) o, si no tiene estilo, un degradado con sus
colores. Encima, la imagen de su URL, si la hay: se descarga la primera vez que hace falta y se
guarda en data/disenos/. Mientras llega, o si falla, se ve solo el fondo.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from ..catalog import BY_KEY
from ..config import DATA_DIR
from ..logs import log
from ..panel import designs
from . import panel_styles, theme

CACHE = DATA_DIR / "disenos"
MAX_SIDE = 1600
MAX_BYTES = 25 * 1024 * 1024
VEIL = .35                 # cuánto se oscurece la imagen para que se lea lo de encima
STILL = 5.0                # con el fondo quieto, el momento del bucle que se ve


class DesignCache(QObject):
    loaded = Signal(str)          # el diseño cuya imagen acaba de llegar

    _instance: "DesignCache | None" = None

    @classmethod
    def get(cls) -> "DesignCache":
        if cls._instance is None:
            cls._instance = DesignCache()
        return cls._instance

    def __init__(self):
        super().__init__()
        self.net = QNetworkAccessManager(self)
        self.mem: dict[str, QPixmap] = {}       # por URL: si la cambias, se baja la nueva
        self.asked: set[str] = set()

    @staticmethod
    def file(design: str, url: str) -> Path:
        return CACHE / f"{design.replace(':', '-')}-{hashlib.sha1(url.encode()).hexdigest()[:8]}.png"

    def pixmap(self, design: str) -> QPixmap | None:
        """La imagen si ya está; si no, la pide (una vez por sesión) y devuelve None."""
        url = designs.url(design)
        if not url:
            return None
        if url in self.mem:
            return self.mem[url]
        pix = QPixmap(str(self.file(design, url)))
        if not pix.isNull():
            self.mem[url] = pix
            return pix
        if url not in self.asked:
            self.asked.add(url)
            self._request(design, url)
        return None

    def _request(self, design: str, url: str):
        req = QNetworkRequest(QUrl(url))
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                         QNetworkRequest.NoLessSafeRedirectPolicy)
        req.setTransferTimeout(20000)
        reply = self.net.get(req)
        reply.downloadProgress.connect(lambda got, _all: got > MAX_BYTES and reply.abort())
        reply.finished.connect(lambda: self._done(design, url, reply))

    def _done(self, design: str, url: str, reply: QNetworkReply):
        data = bytes(reply.readAll()) if reply.error() == QNetworkReply.NoError else b""
        why = reply.errorString() if not data else "no es una imagen"
        reply.deleteLater()
        if not self.store(design, url, data):
            log.warning("Panel: sin la imagen del diseño %s (%s). Se usa el fondo pintado", design, why)

    def store(self, design: str, url: str, data: bytes) -> bool:
        img = QImage()
        if not data or not img.loadFromData(data):
            return False
        if max(img.width(), img.height()) > MAX_SIDE:
            img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        path = self.file(design, url)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            for old in path.parent.glob(f"{design.replace(':', '-')}-*.*"):
                old.unlink()                                 # la de una URL anterior
            img.save(str(path), "PNG")                       # PNG: conserva lo transparente
        except OSError as e:
            log.warning("Panel: no se ha podido guardar la imagen del diseño: %s", e)
        self.mem[url] = QPixmap.fromImage(img)
        self.loaded.emit(design)
        return True


def paint(p: QPainter, r: QRectF, design: str) -> panel_styles.Frame | None:
    """El fondo del juego y, encima, la imagen entera y centrada, sin estirarla ni recortarla."""
    st, frame = panel_styles.style(design), None
    if st:
        p.save()
        p.translate(r.topLeft())
        frame = panel_styles.draw(p, r.width(), r.height(), st)
        p.restore()
    else:
        gradient(p, r, design)
    pix = DesignCache.get().pixmap(design)
    if pix is None:
        return frame
    k = min(r.width() / pix.width(), r.height() / pix.height())
    w, h = pix.width() * k, pix.height() * k
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawPixmap(QRectF(r.x() + (r.width() - w) / 2, r.y() + (r.height() - h) / 2, w, h),
                 pix, QRectF(pix.rect()))
    return frame


def gradient(p: QPainter, r: QRectF, design: str):
    key, variant = designs.split(design)
    a, b = BY_KEY[key].colors if key in BY_KEY else (theme.SURFACE_4, theme.SURFACE)
    g = QLinearGradient(r.topLeft(), QPointF(r.x() + r.width() * .6, r.bottom()))
    if variant == designs.SHINY:                             # al revés y con brillo dorado
        g.setColorAt(0, QColor(b))
        g.setColorAt(.5, QColor(theme.mix(a, theme.LIVE, .65)))
        g.setColorAt(1, QColor(a))
    else:
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
    p.fillRect(r, g)


def scene(design: str, w: int, h: int, ratio: float, still: bool = True) -> panel_styles.Scene:
    """El fondo del panel a su tamaño exacto y lo que se mueve encima. Si es `still`, va ya pintado."""
    pix = QPixmap(max(1, round(w * ratio)), max(1, round(h * ratio)))
    pix.setDevicePixelRatio(ratio)
    p = QPainter(pix)
    r = QRectF(0, 0, w, h)
    frame = paint(p, r, design)
    image = DesignCache.get().pixmap(design) is not None
    if frame is None or image:                               # el fondo pintado ya es oscuro
        p.fillRect(r, QColor(glass(theme.BG, VEIL)))
    out = panel_styles.Scene()
    if frame is not None:
        panel_styles.movers(out, frame, w, h, panel_styles.style(design), ratio, image)
        if still:
            out.paint(p, STILL)
    p.end()
    out.pix = pix
    return out


def background(design: str, w: int, h: int, ratio: float) -> QPixmap:
    return scene(design, w, h, ratio).pix


def thumb(design: str, w: int, h: int, ratio: float = 2) -> QPixmap:
    pix = QPixmap(round(w * ratio), round(h * ratio))
    pix.setDevicePixelRatio(ratio)
    p = QPainter(pix)
    if design:
        k = w / panel_styles.SLICE                           # en pequeño, el mismo dibujo que en el panel
        p.scale(k, k)
        paint(p, QRectF(0, 0, w / k, h / k), design)
    else:
        p.fillRect(QRectF(0, 0, w, h), QColor(theme.BG_CUT))
    p.end()
    return pix


def glass(color: str, alpha: float) -> str:
    """El mismo color, dejando ver lo de detrás (#AARRGGBB)."""
    return f"#{round(alpha * 255):02X}{color.lstrip('#')}"
