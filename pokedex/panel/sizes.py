"""Cuánto ocupan el juego y el panel en cada consola. Solo cuentas: ni Qt ni Windows.

Todo va en píxeles físicos salvo lo que acaba en `_dip` (píxeles al 100 %).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

PANEL_MIN = 320
PANEL_MAX = 480
STRIP = 44          # plegado


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h


@dataclass(frozen=True)
class Screen:
    w: int
    h: int
    whole: bool          # solo escalas enteras mientras quepan (pixel art)


SCREENS = {
    "gb": Screen(160, 144, True),
    "gbc": Screen(160, 144, True),
    "gba": Screen(240, 160, True),
    "nds": Screen(256, 384, True),       # las dos pantallas, una sobre otra
    "3ds": Screen(400, 480, False),      # las dos pantallas, una sobre otra
    "switch": Screen(1280, 720, False),
}


@dataclass(frozen=True)
class Fit:
    game: tuple[int, int]      # la imagen del juego
    scale: float               # veces la pantalla nativa
    window: Rect               # ventana del emulador, con sus bordes y menús
    panel: Rect


def fit(platform: str, work: Rect, chrome: tuple[int, int], dpi: float = 1.0, side: str = "right",
        panel_dip: int | None = None, strip: bool = False) -> Fit:
    """Coloca el juego y el panel, pegados y centrados, en el área libre del monitor.

    `chrome`: lo que la ventana del emulador añade a la imagen (bordes, título, menús).
    `panel_dip`: ancho elegido por el usuario; sin él, un cuarto de la pantalla o lo que deje
    libre el juego (de 320 a 480).
    """
    scr = SCREENS[platform]
    want_dip = panel_dip or work.w / dpi * 0.25
    want = STRIP * dpi if strip else min(PANEL_MAX, max(PANEL_MIN, want_dip)) * dpi
    least = want if strip or panel_dip else PANEL_MIN * dpi
    room_h = work.h - chrome[1]

    def largest(panel_w: float) -> float:
        return max(0.1, min((work.w - chrome[0] - panel_w) / scr.w, room_h / scr.h))

    scale = largest(want)
    if scr.whole and largest(least) >= 1:
        # Estrechar el panel merece la pena solo si el juego gana un aumento entero
        scale = max(int(scale), int(largest(least)))
    game = round(scr.w * scale), round(scr.h * scale)
    win_w, win_h = game[0] + chrome[0], game[1] + chrome[1]
    if not strip and not panel_dip:
        want = min(PANEL_MAX * dpi, max(want, work.w - win_w))      # aprovecha lo que sobra
    panel_w = max(1, min(round(want), work.w - win_w))

    x = work.x + max(0, (work.w - win_w - panel_w) // 2)
    y = work.y + max(0, (work.h - win_h) // 2)
    left = side == "left"
    return Fit(game, scale,
               Rect(x + (panel_w if left else 0), y, win_w, win_h),
               Rect(x if left else x + win_w, y, panel_w, win_h))


def beside(window: Rect, panel_w: int, side: str) -> Rect:
    """El panel pegado a la ventana, con su misma altura."""
    x = window.x - panel_w if side == "left" else window.right
    return Rect(x, window.y, panel_w, window.h)


def pull_inside(window: Rect, panel_w: int, side: str, work: Rect) -> Rect:
    """Mueve la ventana lo justo para que el conjunto quede dentro del monitor (si cabe)."""
    left = window.x - (panel_w if side == "left" else 0)
    total = window.w + panel_w
    x = max(work.x, min(left, work.right - total))
    y = max(work.y, min(window.y, work.bottom - window.h))
    return window._replace(x=x + (panel_w if side == "left" else 0), y=y)
