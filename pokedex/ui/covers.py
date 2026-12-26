"""Portadas: la tuya (data/covers/<id>.png|jpg), la oficial o una generada al vuelo.

Las de Switch no van en el repositorio: se descargan la primera vez de la web de Nintendo y se
guardan en data/covers/switch/. Sin internet se usa la generada."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QPolygonF
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from ..catalog import PLATFORMS
from ..config import COVERS_DIR
from ..romscan import Game
from . import theme

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "covers"

MAX_SIDE = 640
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
_cache: dict[str, QPixmap] = {}


def custom_cover_path(game: Game) -> Path | None:
    for ext in IMAGE_EXT:
        p = COVERS_DIR / f"{game.id}{ext}"
        if p.exists():
            return p
    return None


def set_custom_cover(game: Game, image: Path):
    remove_custom_cover(game)
    COVERS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(image, COVERS_DIR / f"{game.id}{image.suffix.lower()}")
    _cache.pop(game.id, None)


def remove_custom_cover(game: Game):
    p = custom_cover_path(game)
    if p:
        p.unlink()
    _cache.pop(game.id, None)


def bundled_cover_path(game: Game) -> Path | None:
    """Carátula oficial incluida en el repositorio (pokedex/assets/covers/<juego>.jpg)."""
    entry = getattr(game, "entry", None)
    if entry is None:
        return None
    for ext in (".jpg", ".png", ".webp"):
        p = ASSETS_DIR / f"{entry.key}{ext}"
        if p.exists():
            return p
    return None


# Iconos oficiales de la eShop (los mismos que enseña la consola), en español cuando existe
ESHOP = "https://img-eshop.cdn.nintendo.net/i/"
SWITCH_ICONS = {
    "letsgopikachu": "68319146899bcac903887a25ff13c361b86c2980f5fb3231cc7863188ffce251",
    "letsgoeevee": "cf0dbdcad11b124c3a3090f7cf331fd484e1260efd91cf7208edfc9b621b3bdf",
    "sword": "1b3804712525994264a7988c04f3ce7ce00c1d38330cccb9c02588885666f44a",
    "shield": "bc363f16ee8044aead9b5ff5a318fa8154374486dbab56cfa11dde682e7e4b8f",
    "brilliantdiamond": "96dfa92d6b68e341b24cf0a74e8aa4984ab3f48e48494a26956b21e51704f14a",
    "shiningpearl": "b95547bc3ab32d5af4e654146850d23ce34e2df1065718945f6741de5900cbef",
    "legendsarceus": "96acc14bf510d575c210eae08b6372fd5a536dea802da5c0331b39c4c358fe7c",
    "scarlet": "86de34efdeaad758955a1a236e0e9e5fa7a4a248846c6e7ad629b72516165d4d",
    "violet": "a979ee6242242be1310929653a12d8e8c8bf41eeaa552364563ce971b0ee799d",
}


class CoverLoader(QObject):
    """Descarga las portadas de Switch que falten y avisa con `loaded` cuando llegan."""
    loaded = Signal()
    _instance: "CoverLoader | None" = None

    @classmethod
    def get(cls) -> "CoverLoader":
        if cls._instance is None:
            cls._instance = CoverLoader()
        return cls._instance

    def __init__(self):
        super().__init__()
        self.net = QNetworkAccessManager(self)
        self.asked: set[str] = set()

    def path(self, game: Game) -> Path | None:
        """La portada descargada; si falta, la pide (una vez por sesión) y devuelve None."""
        key = getattr(getattr(game, "entry", None), "key", "")
        if key not in SWITCH_ICONS:
            return None
        p = COVERS_DIR / "switch" / f"{key}.jpg"
        if p.exists():
            return p
        if key not in self.asked:
            self.asked.add(key)
            req = QNetworkRequest(QUrl(f"{ESHOP}{SWITCH_ICONS[key]}.jpg"))
            req.setTransferTimeout(20000)
            reply = self.net.get(req)
            reply.finished.connect(lambda: self._done(p, reply))
        return None

    def _done(self, path: Path, reply: QNetworkReply):
        data = bytes(reply.readAll()) if reply.error() == QNetworkReply.NoError else b""
        reply.deleteLater()
        self.store(path, data)

    def store(self, path: Path, data: bytes):
        img = QImage()
        if not data or not img.loadFromData(data):
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            img.scaled(600, 600, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(
                str(path), "JPG", 90)
        except OSError:
            return
        _cache.clear()
        self.loaded.emit()


def cover_for(game: Game) -> QPixmap:
    """Portada entera, sin recortar: la tuya (data/covers) → la oficial → una generada."""
    if game.id not in _cache:
        pix = None
        for path in (custom_cover_path(game), bundled_cover_path(game),
                     CoverLoader.get().path(game)):
            loaded = QPixmap(str(path)) if path else QPixmap()
            if not loaded.isNull():
                pix = loaded.scaled(MAX_SIDE, MAX_SIDE, Qt.KeepAspectRatio,
                                    Qt.SmoothTransformation)
                break
        _cache[game.id] = pix or generate_cover(game)
    return _cache[game.id]


def _is_light(color: QColor) -> bool:
    return (0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()) > 170


def generate_cover(game: Game) -> QPixmap:
    """Portada para los juegos sin carátula: los dos colores del juego partidos por un corte."""
    if game.entry:
        c1, c2 = (QColor(c) for c in game.entry.colors)
        big = game.entry.short
    else:
        c1, c2 = QColor(theme.SURFACE_4), QColor(theme.SURFACE)
        big = game.title
    side = 400
    pix = QPixmap(side, side)
    pix.fill(c1)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(c2)
    p.drawPolygon(QPolygonF([QPointF(side * 0.62, 0), QPointF(side, 0), QPointF(side, side),
                             QPointF(side * 0.62 - side * theme.CUT, side)]))
    ink = QColor(theme.ON_ACCENT if _is_light(c1) else theme.WHITE)
    box = QRectF(28, 28, side - 56, side * 0.62)
    for size in range(58, 21, -2):
        p.setFont(theme.display_font(size))
        need = p.fontMetrics().boundingRect(box.toRect(), Qt.TextWordWrap, big)
        if need.width() <= box.width() and need.height() <= box.height():
            break
    p.setPen(ink)
    p.drawText(box, Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop, big)
    p.setFont(theme.text_font(25, 600))
    p.drawText(QRectF(28, side - 66, side - 56, 40), Qt.AlignLeft | Qt.AlignVCenter,
               PLATFORMS[game.platform]["name"])
    p.end()
    return pix
