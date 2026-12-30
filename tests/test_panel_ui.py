"""El panel de locke por fuera: lo que se pulsa, los casos raros y cómo convive con el launcher."""
import os
import random
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pokedex.catalog import BY_KEY  # noqa: E402
from pokedex.config import Config  # noqa: E402
from pokedex.panel import simulator, state, store  # noqa: E402
from pokedex.ui import theme  # noqa: E402
from pokedex.ui.panel_sheets import PanelView  # noqa: E402
from pokedex.ui.sprites import SpriteCache  # noqa: E402

SIZES = [(480, 1013), (435, 613), (400, 700), (320, 940), (320, 420), (44, 940), (44, 300)]


@pytest.fixture(autouse=True)
def app(monkeypatch):
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    monkeypatch.setattr(SpriteCache, "_request", lambda *_: None)      # sin internet
    return a


def view_of(case="normal", size=(480, 1013), **prefs):
    v = PanelView(simulator.demo(case), {**store.DEFAULTS, "strip": size[0] < 100, **prefs})
    v.resize(*size)
    v.show()
    v.grab()
    return v


def hover(v, key):
    """Lleva el ratón a la fila para que aparezcan sus botones, como al pasar por encima."""
    z = next(z for z in v.board.zones if z.key == key)
    v.board._mouse = QPointF(z.rect.x() + 4, z.rect.center().y())
    v.board.update()
    v.grab()


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("case", simulator.CASES)
def test_every_case_fits_every_size(case, size, caplog):
    v = view_of(case, size)
    v.board.graves_open = True
    v.grab()
    assert not caplog.records                                # nada ha fallado al pintar
    for z in v.board.zones:                                   # y nada pulsable queda fuera
        if z.click:
            assert z.rect.x() >= -1 and z.rect.right() <= size[0] + 1, z.key
            assert z.rect.y() >= -1 and z.rect.bottom() <= size[1] + 1, z.key


@pytest.mark.parametrize("size", [(480, 1013), (435, 613), (320, 940), (320, 520)])
def test_common_things_take_one_click(size):
    v = view_of(size=size)
    b, run = v.board, v.run
    first = run.s["equipo"][0]["id"]
    hover(v, "pokemon0")
    assert b.click("nivel+0") and run.mon(first)["nivel"]["valor"] == 24
    v.grab()
    assert b.click("nivel−0") and b.click("caido0")
    assert run.mon(first)["estado"]["valor"] == state.FALLEN and run.lives == 3
    assert b.click("deshacer") and run.lives == 4
    v.grab()
    assert b.click("llama3") and run.lives == 3
    v.grab()
    assert b.click("llama4") and run.lives == 4
    assert b.click("siguiente") and run.next_gym()[0] == 3
    v.grab()
    assert b.click("medalla2") and run.next_gym()[0] == 2         # y otra vez, la quita
    v.grab()
    assert b.click("limite+") is False                            # solo con el ratón encima
    hover(v, "limite")
    cap = run.cap
    assert b.click("limite+") and run.cap == cap + 1


def test_question_can_be_answered():
    v = view_of("dudas")
    n = len(v.run.s["dudas"])
    v.grab()
    assert v.board.click("si0") and v.board.click("no1")
    assert len(v.run.s["dudas"]) == n - 2 and v.run.lives == 3


def test_real_mouse_click():
    v = view_of()
    z = next(z for z in v.board.zones if z.key == "llama0")
    QTest.mouseClick(v.board, Qt.LeftButton, pos=z.rect.center().toPoint())
    assert v.run.lives == 3


def play(v, steps=12):
    """Pinta el momento entero, como si pasara el tiempo, y pasa al siguiente."""
    for k in range(steps):
        v.board._ms = v.board.moment.length * k / steps
        v.grab()
    v.board._next_moment()


def test_moments_play_and_end():
    v = view_of()
    v.run.apply({"tipo": "cae", "pokemon": v.run.s["equipo"][0]["id"]})
    assert v.board.moment.kind == "cae"
    play(v)
    assert v.board.moment.kind == "vida" and v.board.moment.who == {"vidas": (4, 3)}    # después, la vida
    play(v)
    assert v.board.moment is None and not v.board._clock.isActive()
    v.run.undo()
    assert v.board.moment is None                            # deshacer no se celebra


HAPPENS = {
    "nivel": lambda r, e: {"tipo": "datos", "pokemon": e[0]["id"], "nivel": 24},
    "evoluciona": lambda r, e: {"tipo": "datos", "pokemon": e[1]["id"], "especie": 26},
    "captura": lambda r, e: {"tipo": "entra", "especie": 129, "nivel": 9, "ref": "AA"},
    "saca": lambda r, e: {"tipo": "entra", "de_reserva": r.s["reserva"][0]["id"]},
    "revive": lambda r, e: {"tipo": "revive", "pokemon": r.s["cementerio"][0]["id"]},
    "pc": lambda r, e: {"tipo": "guarda", "especie": 10, "nivel": 3, "ref": "BB"},
    "medalla": lambda r, e: {"tipo": "medalla", "gimnasio": 2},
    "duda": lambda r, e: {"tipo": "estado", "pokemon": e[2]["id"], "estado": "debilitado"},
    "cae": lambda r, e: {"tipo": "cae", "pokemon": e[1]["id"]},
    "vida": lambda r, e: {"tipo": "vida", "cambio": -4},
    "gana": lambda r, e: {"tipo": "vida", "cambio": 40},
    "derrota": lambda r, e: {"tipo": "derrota"},
    "liga": lambda r, e: {"tipo": "medalla", "gimnasio": 8},
}


@pytest.mark.parametrize("size", [(480, 1013), (320, 520), (44, 940), (44, 300)])
@pytest.mark.parametrize("kind", HAPPENS)
def test_every_moment(kind, size, caplog):
    """Cada cosa que pasa se anima en todos los tamaños, suena una vez y deja todo pulsable."""
    from pokedex.panel import sonidos
    v = view_of(size=size)
    run, heard = v.run, []
    if kind in ("captura", "saca"):
        run.apply({"tipo": "quita", "pokemon": run.s["equipo"][-1]["id"]})
        run.apply({"tipo": "guarda", "especie": 11, "nivel": 3, "ref": "CC"}, "auto")
        v.board._quiet()
        v.grab()
    v.board.play = heard.append
    assert run.apply(HAPPENS[kind](run, run.s["equipo"]), "auto")
    assert v.board.moment.kind == kind and sonidos.path(kind).exists()
    play(v)
    assert heard == [kind] + (["vida"] if kind == "cae" else [])
    while v.board.moment:
        play(v, 3)
    v.grab()
    assert not caplog.records
    if size[0] > 100:
        assert {"vidas", "masvida", "pc", "cementerio", "menu"} <= {z.key for z in v.board.zones}


def test_moments_wait_their_turn():
    """Lo que está en la cola se sigue viendo como estaba, y lo repetido se junta."""
    v = view_of()
    run, b, team = v.run, v.board, v.run.s["equipo"]
    one, two = team[0]["id"], team[1]["id"]
    run.apply({"tipo": "medalla", "gimnasio": 2}, "auto")
    with run.together():
        run.apply({"tipo": "datos", "pokemon": one, "nivel": 24, "especie": 6}, "auto")
        run.apply({"tipo": "datos", "pokemon": two, "nivel": 23}, "auto")
    run.apply({"tipo": "datos", "pokemon": one, "nivel": 26}, "auto")
    run.apply({"tipo": "vida", "cambio": -1})
    assert b.moment.kind == "medalla" and [m.kind for m in b._queue] == ["nivel", "evoluciona", "vida"]
    assert b._queue[0].who == {one: (23, 26), two: (22, 23)}
    assert b._level(team[0]) == 23 and b._waiting("vidas", "vida") == 4
    v.grab()
    b._next_moment()
    b._ms = b.moment.length
    assert b._level(team[0]) == 26 and b._waiting(one, "evoluciona")[0] == 5
    run.edit(lambda s: s.update(nombre="Otra"))
    assert b.moment is None and not b._queue


def test_only_the_moving_part_is_repainted():
    v = view_of()
    v.run.apply({"tipo": "datos", "pokemon": v.run.s["equipo"][0]["id"], "nivel": 24}, "auto")
    v.grab()
    photo, zones = v.board._photo, len(v.board.zones)
    area = v.board._area()
    assert photo and area.height() < v.height() / 3
    v.board._ms = 700
    v.grab()
    assert v.board._photo is photo and len(v.board.zones) == zones


def test_moments_can_be_turned_off():
    v = view_of(anim=False)
    heard = []
    v.board.play = heard.append
    v.run.apply({"tipo": "vida", "cambio": -1})
    assert v.board.moment is None and heard == ["vida"]
    v.hide()
    v.run.apply({"tipo": "vida", "cambio": -1})
    assert heard == ["vida"]                                 # escondido, ni se ve ni se oye


@pytest.mark.parametrize("size", [(480, 1013), (320, 520), (44, 940)])
@pytest.mark.parametrize("total", [1, 9, 13, 30, 31, 500, 9999])
def test_any_number_of_lives(total, size, caplog):
    v = view_of(size=size)
    v.run.edit(lambda s: (s["vidas"].update(total=total), s["vidas"]["quedan"].update(valor=total)))
    v.grab()
    assert v.run.lives == total and not caplog.records
    if size[0] > 100 and total < state.LIVES_MAX:
        assert v.board.click("masvida")
        assert (v.run.lives, v.run.s["vidas"]["total"]) == (total + 1, total + 1)


def test_sheets(app):
    v = view_of("normal", (320, 520))
    asked = []
    v.keyboard.connect(lambda on, back: asked.append((on, back)))
    v._asked("anadir", "")
    assert v.sheet and asked == [(True, True)]               # se viene a escribir: pide el teclado
    v.close_sheet()
    assert asked[-1] == (False, True)
    v.run.apply({"tipo": "quita", "pokemon": v.run.s["equipo"][0]["id"]})
    v._asked("anadir", "")
    v.sheet.species.edit.setText("pikach")
    v.sheet.species._typed("pikach")
    v.sheet.nick.setText("Chispa")
    v.sheet.route.setText("Bosque Verde")
    v.sheet.save()
    new = v.run.s["equipo"][-1]
    assert (new["especie"]["valor"], new["mote"]["valor"]) == (25, "Chispa") and v.sheet is None
    assert v.run.s["capturas"][0]["ruta"] == "Bosque Verde"
    v._asked("pokemon", new["id"])
    v.sheet.nick.setText("Rayo")
    v.sheet.save()
    assert v.run.mon(new["id"])["mote"]["valor"] == "Rayo"
    v._asked("mas", "")
    v.sheet.route.setText("Ruta 9")
    v.sheet._route(False)
    assert v.run.s["capturas"][0] == {"ruta": "Ruta 9", "especie": 0, "mote": "", "lograda": False}
    app.processEvents()
    v._asked("tumba", v.run.s["cementerio"][0]["id"])
    v.sheet.where.setText("Torre Pokémon")
    v.sheet.save()
    assert v.run.s["cementerio"][0]["donde"] == "Torre Pokémon"
    orders = []
    v.order.connect(lambda what, value: orders.append((what, value)))
    v._asked("menu", "")
    v.sheet._again()
    assert not orders                                        # pide confirmarlo
    v.sheet._again()
    assert orders == [("retry", None)]


def test_volume(monkeypatch):
    import wave
    from pokedex.panel import sonidos
    heard = []
    monkeypatch.setattr(sonidos, "play", lambda kind, volume=100: heard.append(volume))
    v = view_of("normal", (320, 900))
    asked = []
    v.order.connect(lambda what, value: asked.append((what, value)))
    v._asked("menu", "")
    bar = v.sheet.volume
    assert bar.value() == 100 and bar.isEnabled()
    bar.setSliderDown(True)
    for x in (80, 60, 40):
        bar.setValue(x)
    assert not asked and not heard                           # arrastrando no suena ni se guarda
    bar.setSliderDown(False)
    assert asked == [("volume", 40)] and heard == [40]
    v._sound("cae")
    v._order("volume", 0)
    assert heard == [40, 40]                                 # a cero no hay muestra
    v._order("sound", False)
    v._sound("cae")
    assert heard == [40, 40]
    # la copia floja: igual de larga y con menos fuerza
    def peak(f):
        with wave.open(f, "rb") as w:
            return w.getnframes(), max(map(abs, memoryview(w.readframes(w.getnframes())).cast("h")))
    import io
    full, half = peak(str(sonidos.path("nivel"))), peak(io.BytesIO(sonidos.softer("nivel", 50)))
    assert half[0] == full[0] and abs(half[1] - full[1] / 4) <= 1
    assert [sonidos.level(x) for x in (None, "x", float("nan"), -5, 250, 30)] == [100, 100, 100, 0, 100, 30]


def test_unknown_pokemon_of_a_hack():
    v = view_of("vacio")
    v._asked("anadir", "")
    v.sheet.species.edit.setText("Zzyzx")
    v.sheet.save()
    m = v.run.s["equipo"][0]
    assert m["especie"]["valor"] == 0 and state.name_of(m) == "Zzyzx"
    v.grab()


def test_clicking_elsewhere_while_typing_does_not_steal_focus():
    v = view_of("vacio")
    asked = []
    v._asked("anadir", "")
    v.keyboard.connect(lambda on, back: asked.append((on, back)))
    v.lost_window()
    v.close_sheet()
    assert asked == [(False, False)]


@pytest.mark.parametrize("seed", range(6))
def test_long_random_game(seed, caplog):
    """Trescientos sucesos inventados: el estado siempre se puede guardar y pintar."""
    rng = random.Random(seed)
    v = view_of("vacio", (320, 520))
    v.run.s["confirmar_solo"] = seed % 2 == 0
    for n in range(300):
        e = simulator.something(v.run, rng)
        if not e:
            break
        v.run.apply(e, rng.choice(["auto", "manual"]))
        if n % 20 == 0:
            v.grab()
        if rng.random() < .1:
            v.run.undo()
        s = v.run.s
        assert 0 <= v.run.lives <= s["vidas"]["total"] and len(s["equipo"]) <= 6
        assert {**state.clean(s), "cambiado": 0} == {**s, "cambiado": 0}
    assert not caplog.records


# --- con el launcher
@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PANEL_DIR", tmp_path / "panel")
    monkeypatch.setattr(store, "_open", {})
    g = types.SimpleNamespace(id="gba-rojo", title="Pokémon Edición Rojo Fuego", platform="gba",
                              entry=BY_KEY["firered"], is_cia=False, randomized=False)
    return g, Config(tmp_path / "config.json")


def test_setup_dialog(game):
    from pokedex.ui.panel_setup import PanelSetupDialog
    g, config = game
    d = PanelSetupDialog(g, config)
    d.run.apply({"tipo": "vida", "cambio": -2})
    d.run.apply({"tipo": "medalla", "gimnasio": 0})
    d.build()
    assert d.kind.currentData() == "nuzlocke" and d.total.value() == 5
    d.name.setText("Sábados")
    d.total.setValue(3)
    d.kind.setCurrentIndex(d.kind.findData("reto"))
    assert d.rival.isEnabled() and "ruleta" in d.rules.toPlainText()
    d.table.item(1, 3).setText("nivel 25")
    d.save()
    s = d.run.s
    assert (s["nombre"], s["tipo"], d.run.lives, d.run.cap) == ("Sábados", "reto", 1, 25)
    d2 = PanelSetupDialog(g, config)
    d2.how.setCurrentIndex(d2.how.findData("0"))
    d2._gyms_changed()
    d2.save()
    assert d2.run.s["gimnasios"] == [] and d2.run.cap == 0


def test_setup_offers_the_levels_of_the_random_rom(game):
    from pokedex.ui.panel_setup import PanelSetupDialog
    g, config = game
    assert PanelSetupDialog(g, config).how.findData("rom") < 0
    g.id, g.randomized, g.rando = "rnd-rojo", True, {"values": {"TrainersLevelModifier": 20}}
    d = PanelSetupDialog(g, config)
    column = lambda: [int("".join(filter(str.isdigit, d.table.item(i, 3).text()))) for i in range(3)]
    assert column() == [17, 25, 29] and "+20 %" in d.how.itemText(d.how.findData("rom"))
    d.how.setCurrentIndex(d.how.findData("juego"))
    d._gyms_changed()
    assert column() == [14, 21, 24]
    d.save()
    assert PanelSetupDialog(g, config).run.cap == 14            # lo elegiste tú: se queda
    d.how.setCurrentIndex(d.how.findData("rom"))
    d._gyms_changed()
    assert column() == [17, 25, 29]


def test_saving_the_setup_does_not_freeze_the_limits(game):
    """Entrar en la configuración y guardar sin tocar los límites no los deja puestos a mano."""
    from pokedex.ui.panel_setup import PanelSetupDialog
    g, config = game
    g.randomized, g.rando = True, {"values": {}}                 # como la versión que no los seguía
    d = PanelSetupDialog(g, config)
    d.total.setValue(20)
    d.save()
    del d.run.s["limite"]["niveles"]
    d.run._store()
    store._open.clear()
    g.rando = {"values": {"TrainersLevelModifier": 20}}
    d = PanelSetupDialog(g, config)
    assert d.run.cap == 17
    d.save()
    assert store.active(config, g)[0].cap == 17


def test_session_failures_only_close_the_panel(game, monkeypatch):
    """Un fallo del panel lo cierra a él, sin levantar excepciones hacia el launcher."""
    from pokedex.panel import winapi
    from pokedex.ui import panel_session
    g, config = game
    hot = types.SimpleNamespace(set=lambda on: None, stop=lambda: None)
    monkeypatch.setattr(winapi, "HotKey", lambda *a: hot)
    monkeypatch.setattr(panel_session.Dock, "start", lambda self: None)
    monkeypatch.setattr(winapi, "foreground", lambda: 1 / 0)
    s = panel_session.PanelSession(g, config, 123)
    gone = []
    s.closed.connect(lambda: gone.append(1))
    s.dock.hwnd = None
    s._watch_front()
    s._watch_front()
    assert gone == [1] and s.over


def test_session_orders_are_remembered(game, monkeypatch):
    from pokedex.panel import winapi
    from pokedex.ui import panel_session
    g, config = game
    monkeypatch.setattr(winapi, "HotKey", lambda *a: types.SimpleNamespace(set=lambda on: None,
                                                                         stop=lambda: None))
    monkeypatch.setattr(panel_session.Dock, "start", lambda self: None)
    s = panel_session.PanelSession(g, config, 123)
    for what, value in (("side", "left"), ("width", 320), ("strip", True), ("immersive", True)):
        s._order(what, value)
    first = s.view.run
    s._order("retry", None)
    assert s.view.run is not first and s.view.run.s["contadores"]["intentos"]["valor"] == 2
    s._order("run", first.path)
    assert s.view.run is first
    s.close()
    assert first.listeners == []
    saved = Config(config.path).game(g.id)["panel"]
    assert (saved["side"], saved["width"], saved["strip"], saved["immersive"]) == ("left", 320, True, True)
    assert saved["run"] == first.s["id"]


# --- el panel que se rellena solo
@pytest.mark.parametrize("size", [(435, 900), (320, 520), (480, 570)])
@pytest.mark.parametrize("how", ["directo", "guardado", "otra", "espera", "nueva", ""])
def test_reading_state_is_drawn_and_answers(size, how):
    v = PanelView(simulator.demo("normal"), dict(store.DEFAULTS))
    v.resize(*size)
    v.board.set_reading(how)
    v.show()
    v.grab()
    keys = [z.key for z in v.board.zones]
    assert ("lector" in keys) == (how in ("directo", "guardado"))
    if how not in ("otra", "espera"):
        return
    got = []
    v.order.connect(lambda *a: got.append(a))
    assert v.board.click("aviso") and v.sheet
    from PySide6.QtWidgets import QPushButton
    texts = {b.text().strip(): b for b in v.sheet.findChildren(QPushButton)}
    assert ("Empezar otro intento" in texts) == (how == "otra")
    texts["Seguir con esta partida" if how == "espera" else "Es el mismo locke"].click()
    assert got == [("same", None)]


@pytest.mark.parametrize("size", ((320, 520), (320, 940), (480, 1013)))
def test_the_button_is_always_there(size):
    from pokedex.ui.panel_board import Board
    b = Board(simulator.demo("normal"))
    b.resize(*size)
    b.grab()
    asked = []
    b.asked.connect(lambda what, _who: asked.append(what))
    assert b.click("exportar") and asked == ["exportar"]
    b.set_export("Copiando…")
    assert not b._export_clock.isActive()
    b.set_export("Copiado: el equipo de ahora")
    assert b._export_clock.isActive()
    b.grab()
    b.detach()


def test_the_session_copies_it(game, monkeypatch):
    import time
    from PySide6.QtGui import QGuiApplication
    from pokedex.ui import panel_session
    g, config = game
    monkeypatch.setattr(panel_session.winapi, "foreground", lambda: 0)
    monkeypatch.setattr(panel_session.pkhex, "save_file", lambda *_: None)
    monkeypatch.setattr(panel_session.Dock, "start", lambda self: None)
    monkeypatch.setattr(panel_session.winapi, "HotKey",
                        lambda *a: types.SimpleNamespace(set=lambda on: None, stop=lambda: None))
    s = panel_session.PanelSession(g, config, 123)
    s.view.run.apply({"tipo": "entra", "especie": 25, "nivel": 22})
    s.view._asked("exportar", "")
    end = time.time() + 5
    while "Copiado" not in s.view.board._export[0] and time.time() < end:
        QGuiApplication.processEvents()
        time.sleep(.02)
    assert QGuiApplication.clipboard().text() == "Pikachu\nLevel: 22\n"
    assert "solo especie y nivel" in s.view.board._export[0]
    s.close()
