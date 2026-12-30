"""Los fondos pintados de los diseños y el fondo animado del panel."""
import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtGui import QColor, QImage, QPainter, QRegion  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pokedex.panel import designs, games, simulator, store  # noqa: E402
from pokedex.ui import panel_board, panel_designs, panel_styles, theme  # noqa: E402
from pokedex.ui.panel_sheets import MenuSheet, PanelView  # noqa: E402
from pokedex.ui.sprites import SpriteCache  # noqa: E402

ALL = [f"{key}:{variant}" for key in panel_styles._styles() for variant in designs.VARIANTS]
SIZES = [(480, 1013), (435, 613), (320, 520), (44, 940)]


@pytest.fixture(autouse=True)
def app(monkeypatch):
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    monkeypatch.setattr(SpriteCache, "_request", lambda *_: None)
    monkeypatch.setattr(designs, "_urls", lambda: {})
    return a


def view(design="", size=(480, 1013), case="normal", **prefs):
    v = PanelView(simulator.demo(case), {**store.DEFAULTS, "strip": size[0] < 100, **prefs})
    v.board.set_design(design)
    v.resize(*size)
    v.show()
    v.grab()
    return v


def step(board, ms=45):
    """Una imagen más del fondo, sin esperar."""
    board._calm_last = time.perf_counter() - ms / 1000
    board._breathe()


def light(color: str) -> float:
    q = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    q = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in q]
    return .2126 * q[0] + .7152 * q[1] + .0722 * q[2]


def contrast(a: str, b: str) -> float:
    x, y = sorted((light(a), light(b)))
    return (y + .05) / (x + .05)


def test_every_design_has_both_styles():
    keys = json.loads((games.DATA / "disenos.json").read_text(encoding="utf-8")).keys()
    styles = panel_styles._styles()
    assert styles.keys() == keys
    for key, variants in styles.items():
        assert variants.keys() == set(designs.VARIANTS), key
        assert all(st["motivo"] in panel_styles.MOTIFS for st in variants.values()), key
        assert variants["normal"] != variants["shiny"], key


@pytest.mark.parametrize("design", ALL)
def test_text_is_readable_over_the_brightest_background(design):
    board = view(design).board
    st = board._style
    for fill, empty, inks in (
            (theme.SURFACE, False, ("TEXT", "MUTED", "WARN", "ACCENT_TEXT")), (theme.SURFACE_2, False, ("TEXT", "MUTED")),
            (theme.SINK, False, ("TEXT", "MUTED", "WARN", "LIVE")), (theme.BG, True, ("TEXT", "MUTED", "DANGER"))):
        glass = board._see(fill, empty)
        seen = theme.mix(st["tope"], "#" + glass[3:], int(glass[1:3], 16) / 255)
        for ink in inks:
            assert contrast(getattr(theme, ink), seen) >= 4.5, (ink, fill)
    for solid in (board._solid(theme.SURFACE), board._solid(theme.SURFACE_3, .5)):
        assert contrast(theme.MUTED, solid) >= 4.5
    assert board._faint() == theme.MUTED


@pytest.mark.parametrize("design", ALL)
def test_nothing_shines_through_a_block(design):
    """Lo de arriba solo vale si el tope se cumple de verdad en la pantalla, y en todo el bucle."""
    v = view(design, case="vacio")
    st, box = v.board._style, next(z.rect for z in v.board.zones if z.key == "hueco3")
    glass = v.board._see(theme.BG, True)
    top = QColor(theme.mix(st["tope"], "#" + glass[3:], int(glass[1:3], 16) / 255))
    for t in range(0, 12, 2):
        v.board._now = float(t)
        img = v.board.grab().toImage()
        for x in range(int(box.x()) + 150, int(box.right()) - 60, 9):       # sin el texto ni el borde
            for y in range(int(box.y()) + 6, int(box.bottom()) - 6, 7):
                c = img.pixelColor(x, y)
                assert c.red() <= top.red() + 2 and c.green() <= top.green() + 2 and c.blue() <= top.blue() + 2


@pytest.mark.parametrize("design", ALL)
@pytest.mark.parametrize("size", SIZES)
def test_every_style_paints_and_moves(design, size, caplog):
    v = view(design, size)
    for _ in range(3):
        step(v.board, 180)
        v.grab()
    v._order("live", False)
    v.grab()
    assert not caplog.records
    assert bool(v.board._scene().motes) == (size[0] >= 100)


@pytest.mark.parametrize("design", ALL)
def test_loop_has_no_jumps(design):
    scene = panel_designs.scene(design, 480, 1013, 1, still=False)
    assert scene.motes and all(abs(m.speed * panel_styles.LOOP % 1) < 1e-6 for m in scene.motes)

    def frame(t):
        img = QImage(480, 1013, QImage.Format_RGB32)
        img.fill(0)
        p = QPainter(img)
        scene.paint(p, t)
        p.end()
        return img
    assert frame(0.0) == frame(panel_styles.LOOP)
    if design.endswith(designs.SHINY):
        assert scene.sweep


@pytest.mark.parametrize("design", ["", *ALL])
def test_only_what_moves_is_repainted_and_nothing_is_left_behind(design, monkeypatch):
    """Lo que se pide repintar cubre todo lo que cambia, y es poco."""
    v = view(design)
    b, asked = v.board, []
    b._dirty = b._moving()
    monkeypatch.setattr(panel_board.QWidget, "update", lambda _s, *a: asked.append(QRegion(*a)))
    before = b.grab().toImage()
    for _ in range(4):
        step(b, 190)
        after, region = b.grab().toImage(), asked.pop()
        for y in range(0, 1013, 3):
            for x in range(0, 480, 3):
                if before.pixel(x, y) != after.pixel(x, y):
                    assert region.contains(QImage(1, 1, QImage.Format_RGB32).rect().translated(x, y))
        assert sum(r.width() * r.height() for r in region) < 480 * 1013 * .4
        before = after


def test_flames_burn_only_with_the_switch_on():
    for prefs, moves in (({}, True), ({"live": False}, False), ({"anim": False}, False)):
        v = view(**prefs)
        one = v.grab().toImage()
        v.board._now = 1.3
        assert (v.grab().toImage() != one) == moves


def test_it_stops_when_nobody_sees_it():
    v = view("sword:shiny")
    b = v.board
    assert b._calm.isActive()
    v._asked("menu", "")                                 # una hoja encima
    step(b)
    assert not b._calm.isActive()
    v.close_sheet()
    v.grab()
    assert b._calm.isActive()
    v.set_strip(True)
    step(b)
    assert not b._calm.isActive()
    v.set_strip(False)
    v.grab()
    v.hide()
    step(b)
    assert not b._calm.isActive()


def test_it_slows_down_if_the_computer_struggles():
    b = view("sword:normal").board
    b._calm_cost = 60
    step(b)
    assert b._calm.interval() == panel_board.CALM_MAX
    b._calm_cost = 1
    for _ in range(12):
        step(b, 400)                                     # pinta rápido, pero llega tarde
    assert b._calm.interval() > panel_board.CALM_MS


def test_moments_keep_working_and_the_background_waits():
    v = view("sword:normal")
    b, now = v.board, v.board._now
    v.run.apply({"tipo": "vida", "cambio": -1})
    assert b.moment
    step(b)
    assert b._now == now
    v.grab()
    b._ms = b.moment.length
    b._tick()
    v.grab()
    step(b)
    assert not b.moment and b._now > now


def test_menu_has_the_switch_and_follows_animations():
    sheet = MenuSheet(simulator.demo(), {**store.DEFAULTS, "anim": False}, [])
    text = [w.text() for w in sheet.findChildren(panel_board.QWidget) if hasattr(w, "text") and callable(w.text)]
    assert "Fondo animado" in text and store.DEFAULTS["live"]


def test_without_style_the_gradient_stays(monkeypatch):
    monkeypatch.setattr(panel_styles, "_styles", lambda: {"x": {"normal": {"motivo": "no existe"}}})
    assert panel_styles.style("x:normal") is None and panel_styles.style("y:shiny") is None
    v = view("x:normal")
    assert not v.board._scene().motes
