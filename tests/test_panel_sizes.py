import pytest

from pokedex.panel.sizes import (PANEL_MAX, PANEL_MIN, SCREENS, STRIP, Rect, beside, fit,
                                 pull_inside)

FULL_HD = Rect(0, 0, 1920, 1032)          # sin la barra de tareas de Windows 11
CHROME = (2, 53)                          # borde, título y menús al 100 %


def together(f, side="right"):
    if side == "right":
        assert f.panel.x == f.window.right
    else:
        assert f.panel.right == f.window.x
    assert (f.panel.y, f.panel.h) == (f.window.y, f.window.h)


@pytest.mark.parametrize("platform,game", [
    ("gb", (960, 864)), ("gbc", (960, 864)), ("gba", (1440, 960)), ("nds", (512, 768)),
    ("switch", (1438, 809))])
def test_sizes_full_hd(platform, game):
    f = fit(platform, FULL_HD, CHROME)
    assert f.game == game
    assert 470 <= f.panel.w <= PANEL_MAX
    together(f)


def test_3ds_fills_the_height():
    f = fit("3ds", FULL_HD, (2, 75))      # Azahar lleva además barra de estado
    assert f.game == (798, 957) and f.window.h <= FULL_HD.h


@pytest.mark.parametrize("platform", SCREENS)
@pytest.mark.parametrize("w,h,bar", [(1920, 1080, 48), (2560, 1600, 48), (1366, 768, 40)])
@pytest.mark.parametrize("dpi", [1.0, 1.25, 1.5])
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("strip", [False, True])
def test_always_inside_and_in_proportion(platform, w, h, bar, dpi, side, strip):
    work = Rect(-w, 20, w, round(h - bar * dpi))         # un segundo monitor a la izquierda
    chrome = (2, round(75 * dpi))
    f = fit(platform, work, chrome, dpi, side, strip=strip)
    left, right = min(f.window.x, f.panel.x), max(f.window.right, f.panel.right)
    assert left >= work.x and right <= work.right
    assert f.window.y >= work.y and f.window.bottom <= work.bottom
    assert abs((left - work.x) - (work.right - right)) <= 1            # centrado
    together(f, side)
    scr = SCREENS[platform]
    assert f.game[0] / f.game[1] == pytest.approx(scr.w / scr.h, abs=0.01)
    if scr.whole and f.scale >= 1:
        assert f.scale == int(f.scale)
    if strip:
        assert f.panel.w == round(STRIP * dpi)
    else:
        assert PANEL_MIN * dpi - 1 <= f.panel.w <= PANEL_MAX * dpi + 1


def test_panel_gives_way_for_a_whole_step():
    """A 2560×1600 y 150 %, estrechar un poco el panel da un aumento más a GBA."""
    f = fit("gba", Rect(0, 0, 2560, 1528), (2, 80), 1.5)
    assert f.scale == 8 and f.panel.w == 638


def test_chosen_width_wins():
    assert fit("switch", FULL_HD, CHROME, panel_dip=360).panel.w == 360
    assert fit("switch", FULL_HD, CHROME, panel_dip=9000).panel.w == PANEL_MAX


def test_tiny_monitor_still_works():
    f = fit("nds", Rect(0, 0, 640, 360), (2, 53))
    assert f.scale < 1 and f.window.bottom <= 360


def test_beside_and_pull_inside():
    win = Rect(1000, 900, 800, 600)
    assert beside(win, 480, "right") == Rect(1800, 900, 480, 600)
    assert beside(win, 480, "left") == Rect(520, 900, 480, 600)
    moved = pull_inside(win, 480, "right", FULL_HD)
    assert moved == Rect(640, 432, 800, 600)
    assert pull_inside(Rect(100, 50, 800, 600), 480, "left", FULL_HD).x == 480
