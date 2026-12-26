"""El acople contra un Windows de mentira que se porta como el de verdad en lo que ha dado guerra:
una ventana maximizada tarda en dejar de estarlo y sus bordes invisibles miden otra cosa."""
import os
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from pokedex.panel import dock as dock_mod
from pokedex.panel import winapi
from pokedex.panel.dock import Dock
from pokedex.panel.sizes import Rect

WORK = Rect(0, 0, 2560, 1600)
GAME, PANEL = 1, 2


class Desk:
    """Dos ventanas: la del emulador (con borde invisible de 13 px y 15 abajo) y el panel."""

    def __init__(self, maximized=False, lag=2, stubborn=None):
        self.raw = {GAME: Rect(100, 100, 900, 700), PANEL: Rect(0, 0, 10, 10)}
        self.zoomed, self.lag, self.stubborn = maximized, lag, stubborn
        self.restoring = 0

    def frame(self, h):
        r = self.raw[h]
        if h == PANEL:
            return r
        if self.zoomed:
            return WORK
        return Rect(r.x + 13, r.y, r.w - 26, r.h - 15)

    def raw_rect(self, h):
        return Rect(-16, -16, 2592, 1632) if h == GAME and self.zoomed else self.raw[h]

    def move(self, h, to, keep_size=False, wait=False):
        raw, seen = self.raw_rect(h), self.frame(h)
        self.raw[h] = Rect(to.x - (seen.x - raw.x), to.y - (seen.y - raw.y),
                           to.w + raw.w - seen.w, to.h + raw.h - seen.h)

    def show(self, h, how):
        if how == winapi.SW_SHOWNOACTIVATE and self.zoomed:
            self.restoring = self.lag

    def maximized(self, h):
        if h == GAME and self.restoring:
            self.restoring -= 1
            if not self.restoring:
                self.zoomed = False
                if self.stubborn:                  # recupera solo su tamaño de antes
                    self.raw[GAME], self.stubborn = self.stubborn, None
        return h == GAME and self.zoomed


@pytest.fixture
def world(monkeypatch):
    QApplication.instance() or QApplication([])
    def make(**kw):
        desk = Desk(**kw)
        fakes = dict(frame=desk.frame, move=desk.move, show=desk.show, maximized=desk.maximized,
                     minimized=lambda h: False, visible=lambda h: True, exists=lambda h: True,
                     fullscreen=lambda h: False, work_area=lambda h: WORK, dpi=lambda h: 2.0,
                     picture=lambda h: (9, Rect(0, 0, desk.frame(GAME).w - 2, desk.frame(GAME).h - 104)),
                     stack_behind=lambda *_: None)
        monkeypatch.setattr(dock_mod, "winapi", types.SimpleNamespace(
            **{k: getattr(winapi, k) for k in dir(winapi) if k.isupper() or k.startswith(("SW_", "EVENT"))},
            **fakes))
        panel = types.SimpleNamespace(winId=lambda: PANEL, isVisible=lambda: True, show=lambda: None,
                                      hide=lambda: None)
        d = Dock(panel, 1, "gba")
        d.hwnd = GAME
        return desk, d
    return make


def settle(d):
    d._again.stop()
    for _ in range(40):
        d.follow()
        if not d._placing:
            break
        d._pursue()
    d._again.stop()


@pytest.mark.parametrize("stubborn", [None, Rect(300, 200, 1000, 900)])
def test_maximize_leaves_room_and_comes_back(world, stubborn):
    desk, d = world()
    d.arrange()
    settle(d)
    normal = desk.frame(GAME)
    assert normal == d.plan.window
    desk.zoomed, desk.stubborn = True, stubborn
    settle(d)
    game, panel = desk.frame(GAME), desk.frame(PANEL)
    assert (game.w + panel.w, game.h, game.right) == (2560, 1600, panel.x)
    desk.zoomed, desk.stubborn = True, stubborn
    settle(d)
    assert desk.frame(GAME) == normal


def test_emulator_that_opens_maximized(world):
    desk, d = world(maximized=True)
    d.arrange()
    settle(d)
    game, panel = desk.frame(GAME), desk.frame(PANEL)
    assert game == d.plan.window and d.plan.game == (1680, 1120)
    assert panel.right <= WORK.right and panel.x == game.right


def test_window_that_refuses_is_left_alone(world):
    desk, d = world(maximized=True, lag=10 ** 9)       # nunca deja de estar maximizada
    d.arrange()
    for _ in range(60):
        d._pursue()
    assert not d._placing
