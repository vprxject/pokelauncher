"""Los diseños del panel: cuándo se ganan, cómo se guardan, de dónde sale la imagen y cómo se eligen."""
import http.server
import json
import os
import threading
import time
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QBuffer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtNetwork import QNetworkProxy  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pokedex.catalog import BY_KEY  # noqa: E402
from pokedex.config import Config  # noqa: E402
from pokedex.panel import designs, games, simulator, state, store, sync, winapi  # noqa: E402
from pokedex.panel.pkm67 import Mon, Snapshot  # noqa: E402
from pokedex.ui import panel_designs, panel_session, panel_styles, theme  # noqa: E402
from pokedex.ui.panel_sheets import AddSheet, DesignSheet, MonSheet, PanelView  # noqa: E402
from pokedex.ui.sprites import SpriteCache  # noqa: E402

URL = "https://ejemplo.test/fondo.png"
ALIVE = []          # las DesignCache con descargas: si Qt pierde una a medias, el test casca


@pytest.fixture(autouse=True)
def app(monkeypatch, tmp_path):
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    monkeypatch.setattr(SpriteCache, "_request", lambda *_: None)
    monkeypatch.setattr(store, "PANEL_DIR", tmp_path / "panel")
    monkeypatch.setattr(store, "_open", {})
    monkeypatch.setattr(panel_designs, "CACHE", tmp_path / "disenos")
    monkeypatch.setattr(panel_designs.DesignCache, "_instance", None)
    monkeypatch.setattr(designs, "_urls", lambda: {})
    return a


def new_run(key="firered"):
    return state.Run(state.new_state("juego", key, "Juego", "gba"))


def add(run, shiny=False, **more):
    run.apply({"tipo": "entra", "especie": 25, "nivel": 50, "variocolor": shiny, **more})
    return run.s["equipo"][-1]["id"]


def league(run, on=True, origin="manual"):
    i = next(i for i, g in enumerate(run.s["gimnasios"]) if g["tipo"] == "liga")
    run.apply({"tipo": "medalla", "gimnasio": i, "conseguida": on}, origin)


def follow(run):
    seen = []
    t = designs.Tracker(lambda *a: seen.append(a))
    t.follow(run)
    return t, seen


def test_normal_or_shiny_depends_on_the_team():
    a, b = new_run(), new_run("emerald")
    add(a)
    add(b)
    add(b, True)
    for run in (a, b):
        follow(run)
        assert not designs.completed(run.s)
        league(run)
    assert designs.unlocked() == ["firered:normal", "emerald:shiny"]


def test_fallen_shiny_counts_but_not_the_pc():
    fallen, stored = new_run("ruby"), new_run("sapphire")
    fallen.apply({"tipo": "cae", "pokemon": add(fallen, True)})
    stored.apply({"tipo": "reserva", "pokemon": add(stored, True)})
    for run in (fallen, stored):
        follow(run)
        league(run)
    assert designs.unlocked() == ["ruby:shiny", "sapphire:normal"]


def test_both_variants_are_kept_and_each_run_gives_one():
    one, two = new_run(), new_run()
    _, seen = follow(one)
    league(one)
    add(one, True)                                       # ya había acabado: no cambia nada
    follow(two)
    add(two, True)
    league(two)
    assert seen == [("firered:normal", True)]
    assert designs.unlocked() == ["firered:normal", "firered:shiny"]


def test_undo_takes_it_back_only_if_just_won():
    run = new_run()
    t, seen = follow(run)
    league(run)
    run.undo()
    assert designs.unlocked() == [] and seen[-1] == ("firered:normal", False)
    add(run, True)                                       # se te olvidó apuntar el variocolor
    league(run)
    assert designs.unlocked() == ["firered:shiny"]
    t.stop()
    follow(run)                                          # otro día
    league(run, False)
    league(run)
    assert designs.unlocked() == ["firered:shiny"]


def test_undo_keeps_what_another_run_won():
    one, two = new_run(), new_run()
    follow(one)
    league(one)
    follow(two)
    league(two)
    two.undo()
    assert designs.unlocked() == ["firered:normal"]


def test_reader_going_back_does_not_take_it():
    run = new_run("x")
    follow(run)
    league(run, True, "auto")
    league(run, False, "auto")
    assert designs.unlocked() == ["x:normal"]


def mon(shiny=True):
    return Mon(ref="A1", dex=25, nick="Pika", level=50, hp=10, max_hp=10, shiny=shiny, egg=False,
               place="", owner=1)


@pytest.mark.parametrize("by_hand", [False, True])
@pytest.mark.parametrize("already", [False, True])
def test_automatic_reading_unlocks(by_hand, already):
    """El lector agrupa lo que manda, y al que apuntaste a mano le corrige el variocolor."""
    run = new_run("x")
    if by_hand:
        run.apply({"tipo": "entra", "especie": 25, "mote": "Pika", "nivel": 50})
    follow(run)
    s = sync.Sync(run)
    if not already:
        s.take(Snapshot([mon()], done={i: i < 8 for i in range(9)}))
        assert designs.unlocked() == []
    s.take(Snapshot([mon()], done={i: True for i in range(9)}))
    assert run.s["equipo"][0]["variocolor"] and designs.unlocked() == ["x:shiny"]


def test_without_league_everything_is_needed():
    run = new_run("legendsarceus")
    follow(run)
    for i in range(4):
        run.apply({"tipo": "medalla", "gimnasio": i})
    assert designs.unlocked() == []
    run.apply({"tipo": "medalla", "gimnasio": 4})
    assert designs.unlocked() == ["legendsarceus:normal"]


def test_unknown_game_or_no_steps_give_nothing():
    run = new_run("")
    follow(run)
    for i in range(8):
        run.apply({"tipo": "medalla", "gimnasio": i})
    empty = new_run()
    empty.edit(lambda s: s.update(gimnasios=[]))
    follow(empty)
    assert designs.unlocked() == []


def test_damaged_file_uses_the_previous_one():
    designs.grant("a", "x:normal")
    designs.grant("b", "y:shiny")
    designs._path().write_text("{", encoding="utf-8")
    assert designs.unlocked() == ["x:normal"]
    designs._path().write_text('{"disenos": {"x:raro": 1, "x:shiny": 1}, "partidas": {}}', encoding="utf-8")
    assert designs.unlocked() == ["x:shiny"]


def test_failing_to_save_does_not_break_the_run(monkeypatch):
    run = new_run()
    _, seen = follow(run)
    monkeypatch.setattr(store, "_write", lambda *_: (_ for _ in ()).throw(OSError("lleno")))
    league(run)
    assert designs.completed(run.s) and seen == []


def test_config_has_every_game_with_panel():
    raw = json.loads((games.DATA / "disenos.json").read_text(encoding="utf-8"))
    assert set(raw) == {k for k, e in BY_KEY.items() if e.platform in panel_session.PLATFORMS}
    for entry in raw.values():
        assert set(entry) == {"normal", "shiny"}
        assert all(v == "" or v.startswith("https://") for v in entry.values())


@pytest.mark.parametrize("value", ["", "  ", None, 3, "file:///etc/passwd", "C:/foto.png"])
def test_bad_urls_are_ignored(value, monkeypatch):
    monkeypatch.setattr(designs, "_urls", lambda: {"x": {"normal": value}, "y": "mal"})
    assert designs.url("x:normal") == designs.url("x:shiny") == designs.url("y:normal") == ""


# --- la imagen y el panel
def png(color="#00FF00"):
    img = QImage(60, 40, QImage.Format_RGB32)
    img.fill(QColor(color))
    b = QBuffer()
    b.open(QBuffer.WriteOnly)
    img.save(b, "PNG")
    return bytes(b.data())


def test_image_replaces_the_gradient_when_it_arrives(monkeypatch):
    monkeypatch.setattr(designs, "_urls", lambda: {"x": {"normal": URL}})
    asked = []
    monkeypatch.setattr(panel_designs.DesignCache, "_request", lambda _s, *a: asked.append(a))
    cache = panel_designs.DesignCache.get()
    v = PanelView(simulator.demo("vacio"), dict(store.DEFAULTS))
    v.resize(480, 900)
    v.board.set_design("x:normal")
    before = v.grab().toImage().pixelColor(6, 400)
    v.grab()
    assert asked == [("x:normal", URL)]                  # una sola vez
    assert not cache.store("x:normal", URL, b"<html>404</html>")
    assert v.grab().toImage().pixelColor(6, 400) == before
    assert cache.store("x:normal", URL, png())
    after = v.grab().toImage().pixelColor(6, 400)
    assert after.green() > 120 > after.blue()
    again = panel_designs.DesignCache()                  # la próxima vez, del disco
    assert again.pixmap("x:normal") is not None and len(asked) == 1


def test_square_transparent_image_fits_whole_over_the_gradient(monkeypatch):
    monkeypatch.setattr(panel_styles, "_styles", lambda: {})      # sin fondo pintado
    monkeypatch.setattr(designs, "_urls", lambda: {"x": {"normal": URL}})
    monkeypatch.setattr(panel_designs.DesignCache, "_request", lambda *_: None)
    img = QImage(475, 475, QImage.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    for x in range(475):                                 # un marco verde pegado al borde
        for i in (*range(20), *range(455, 475)):
            img.setPixelColor(x, i, QColor("#00FF00"))
            img.setPixelColor(i, x, QColor("#00FF00"))
    b = QBuffer()
    b.open(QBuffer.WriteOnly)
    img.save(b, "PNG")
    plain = panel_designs.background("x:normal", 480, 1000, 1).toImage()
    cache = panel_designs.DesignCache.get()
    assert cache.store("x:normal", URL, bytes(b.data()))
    for pix in (panel_designs.background("x:normal", 480, 1000, 1),
                (setattr(panel_designs.DesignCache, "_instance", None),        # y otra vez, del disco
                 panel_designs.background("x:normal", 480, 1000, 1))[1]):
        seen = pix.toImage()
        green = [(x, y) for x, y in ((8, 500), (471, 500), (240, 268), (240, 731))
                 if seen.pixelColor(x, y).green() > 140]
        assert len(green) == 4                           # los cuatro lados, enteros y centrados
        for at in ((240, 500), (240, 250), (240, 750)):  # por dentro y fuera, el degradado
            assert seen.pixelColor(*at) == plain.pixelColor(*at)


@pytest.mark.parametrize("path, good", [("/fondo.png", True), ("/no-existe", False), ("/texto", False)])
def test_real_download(path, good, monkeypatch, app):
    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(404 if self.path == "/no-existe" else 200)
            self.end_headers()
            self.wfile.write(png() if self.path == "/fondo.png" else b"hola")

        def log_message(self, *_):
            pass

    site = http.server.HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{site.server_port}{path}"
    monkeypatch.setattr(designs, "_urls", lambda: {"x": {"shiny": url}})
    cache = panel_designs.DesignCache.get()
    ALIVE.append(cache)
    cache.net.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
    done = []
    store_it = cache.store
    monkeypatch.setattr(cache, "store", lambda *a: done.append(store_it(*a)) or done[-1])
    try:
        assert cache.pixmap("x:shiny") is None
        end = time.monotonic() + 10
        while not done and time.monotonic() < end:
            app.processEvents()
        assert done == [good] and (cache.pixmap("x:shiny") is not None) == good
    finally:
        site.shutdown()
        site.server_close()


@pytest.mark.parametrize("case", simulator.CASES)
@pytest.mark.parametrize("size", [(480, 1013), (435, 613), (320, 420), (44, 940)])
def test_every_case_paints_with_a_design(case, size, caplog):
    v = PanelView(simulator.demo(case), {**store.DEFAULTS, "strip": size[0] < 100})
    v.resize(*size)
    v.board.set_design("sword:shiny")
    v.board.graves_open = True
    v.grab()
    assert not caplog.records


def test_selector_offers_only_the_unlocked():
    designs.grant("a", "x:normal")
    designs.grant("b", "x:shiny")
    v = PanelView(simulator.demo(), {**store.DEFAULTS, "design": "y:normal"})
    assert v.board.design == ""                          # ese no lo tienes
    orders = []
    v.order.connect(lambda *a: orders.append(a))
    v._order("designs", None)
    assert isinstance(v.sheet, DesignSheet) and list(v.sheet.buttons) == ["", "x:normal", "x:shiny"]
    v.sheet.buttons["x:shiny"].click()
    assert v.board.design == "x:shiny" and v.sheet.buttons["x:shiny"].isChecked()
    v.sheet.buttons[""].click()
    assert orders == [("design", "x:shiny"), ("design", "")]


def test_shiny_can_be_set_by_hand():
    run = new_run()
    sheet = AddSheet(run)
    sheet.species._pick(25)
    sheet.bright.setChecked(True)
    sheet.save()
    m = run.s["equipo"][0]
    assert m["variocolor"]
    sheet = MonSheet(run, m["id"])
    sheet.bright.setChecked(False)
    sheet.save()
    assert not run.s["equipo"][0]["variocolor"]
    run.undo()
    assert run.s["equipo"][0]["variocolor"]
    run.s["equipo"][0]["ref"] = "A1"                     # lo sigue el lector: lo dice él
    assert MonSheet(run, m["id"]).bright is None


def test_session_shows_it_saves_it_and_goes_back(monkeypatch, tmp_path):
    monkeypatch.setattr(winapi, "HotKey", lambda *a: types.SimpleNamespace(set=lambda on: None,
                                                                         stop=lambda: None))
    monkeypatch.setattr(panel_session.Dock, "start", lambda self: None)
    config = Config(tmp_path / "config.json")
    entry = BY_KEY["firered"]
    g = types.SimpleNamespace(id="gba-rojo", entry=entry, title=entry.title, platform="gba",
                              randomized=False, is_cia=False, rom_path=tmp_path / "rojo.gba", title_id=None)
    s = panel_session.PanelSession(g, config, 123)
    run = s.view.run
    league(run)
    assert s.view.board.design == "firered:normal" and "Rojo Fuego" in s.view.board.prize
    assert Config(config.path).game(g.id)["panel"]["design"] == "firered:normal"
    run.undo()
    assert s.view.board.design == s.prefs["design"] == s.view.board.prize == ""
    league(run)
    s._order("retry", None)                              # otro intento: el diseño sigue
    assert s.view.board.design == "firered:normal" and designs.unlocked() == ["firered:normal"]
    s.close()
    assert run.listeners == s.view.run.listeners == []
