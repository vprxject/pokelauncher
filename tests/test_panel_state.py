"""Estado del panel: sucesos, vidas, origen de los datos, deshacer y guardado."""
import copy
import json
import types

import pytest

from pokedex.catalog import BY_KEY
from pokedex.config import Config
from pokedex.panel import games, state, store
from pokedex.panel.state import Run


def new_run(**vidas):
    s = state.new_state("gba-x", "firered", "Rojo Fuego", "gba")
    s["vidas"].update(vidas)
    if "total" in vidas:
        s["vidas"]["quedan"] = state.fact(vidas["total"])
    return Run(s)


def join(run, dex=4, nick="Brasa", level=10, origin="manual", **kw):
    assert run.apply({"tipo": "entra", "especie": dex, "mote": nick, "nivel": level, **kw}, origin)
    return run.s["equipo"][-1]["id"]


# --- vidas
def test_a_fallen_costs_a_life():
    r = new_run(total=2)
    a, b, c = join(r), join(r, nick="Dos"), join(r, nick="Tres")
    assert r.apply({"tipo": "cae", "pokemon": a, "donde": "Ruta 3"}) and r.lives == 1
    assert not r.apply({"tipo": "cae", "pokemon": a}) and r.lives == 1        # no cae dos veces
    assert r.s["cementerio"][0]["donde"] == "Ruta 3"
    r.apply({"tipo": "cae", "pokemon": b})
    r.apply({"tipo": "cae", "pokemon": c})
    assert r.lives == 0 and len(r.s["cementerio"]) == 3                       # nunca negativas


def test_lives_by_defeat():
    r = new_run(total=3, modo="derrota")
    r.apply({"tipo": "cae", "pokemon": join(r)})
    assert r.lives == 3
    r.apply({"tipo": "derrota"})
    assert r.lives == 2 and r.s["contadores"]["derrotas"]["valor"] == 1


def test_lives_by_hand_stay_in_range():
    r = new_run(total=1)
    assert r.apply({"tipo": "vida", "cambio": 1})               # las que quieras: suben las dos
    assert (r.lives, r.s["vidas"]["total"]) == (2, 2)
    r.apply({"tipo": "vida", "cambio": -1})
    assert r.apply({"tipo": "vida", "cambio": -1}) and not r.apply({"tipo": "vida", "cambio": -1})
    assert r.lives == 0 and r.undo() == "Una vida menos" and r.lives == 1


# --- equipo
def test_team_limit_reserve_and_revive():
    r = new_run()
    ids = [join(r, nick=str(i)) for i in range(6)]
    assert not r.apply({"tipo": "entra", "especie": 1})
    r.apply({"tipo": "reserva", "pokemon": ids[0]})
    assert len(r.s["equipo"]) == 5
    r.apply({"tipo": "entra", "de_reserva": ids[0]})
    assert len(r.s["equipo"]) == 6 and not r.s["reserva"]
    r.apply({"tipo": "cae", "pokemon": ids[1]})
    r.apply({"tipo": "quita", "pokemon": ids[1]})
    assert len(r.s["equipo"]) == 5 and len(r.s["cementerio"]) == 1
    r.apply({"tipo": "revive", "pokemon": ids[1]})
    assert not r.s["cementerio"] and r.mon(ids[1])["estado"]["valor"] == state.ALIVE
    assert r.lives == 4                                     # la vida no vuelve


def test_level_cap():
    r = new_run()
    a = join(r, level=15)
    assert r.cap == 14 and r.over_cap(r.mon(a))
    r.apply({"tipo": "limite", "cambio": 2})
    assert r.cap == 16 and not r.over_cap(r.mon(a))
    r.apply({"tipo": "medalla", "gimnasio": 0})
    assert r.cap == 21                                      # el extra valía hasta la medalla
    for i in range(1, 9):
        r.apply({"tipo": "medalla", "gimnasio": i})
    assert r.next_gym() is None and r.cap == 0 and not r.over_cap(r.mon(a))


@pytest.mark.parametrize("event", [
    {}, {"tipo": "x"}, {"tipo": "cae"}, {"tipo": "cae", "pokemon": "nadie"}, {"tipo": "vida"},
    {"tipo": "medalla", "gimnasio": 99}, {"tipo": "medalla", "gimnasio": -1},
    {"tipo": "vida", "cambio": "a"}, {"tipo": "captura", "ruta": " "}, {"tipo": "captura", "ruta": 3},
    {"tipo": "borra_captura", "indice": 0}, {"tipo": "entra", "de_reserva": "nadie"},
    {"tipo": "estado", "pokemon": "x", "estado": "raro"}, {"tipo": "revive", "pokemon": "x"}])
def test_bad_events_change_nothing(event):
    r = new_run()
    before = copy.deepcopy(r.s)
    assert not r.apply(event) and r.s == before and not r.can_undo


def test_undo_goes_back_step_by_step():
    r = new_run()
    start = copy.deepcopy(r.s)
    a = join(r)
    r.apply({"tipo": "datos", "pokemon": a, "nivel": 12})
    r.apply({"tipo": "cae", "pokemon": a})
    assert r.can_undo == "Brasa ha caído"
    r.undo()
    assert r.lives == 5 and not r.s["cementerio"] and r.mon(a)["nivel"]["valor"] == 12
    r.undo()
    r.undo()
    r.s["cambiado"] = start["cambiado"]
    assert r.s == start and r.undo() == ""


# --- manual y automático
def test_corrections_win_until_released():
    r = new_run()
    a = join(r, level=10, origin="auto")
    m = r.mon(a)
    assert r.apply({"tipo": "datos", "pokemon": a, "nivel": 11}, "auto")
    assert m["nivel"]["origen"] == "auto" and not r.can_undo
    r.apply({"tipo": "datos", "pokemon": a, "nivel": 20})
    assert m["nivel"]["fijado"] and m["nivel"]["origen"] == "manual"
    assert not r.apply({"tipo": "datos", "pokemon": a, "nivel": 12}, "auto")
    assert m["nivel"]["valor"] == 20 and m["nivel"]["auto"] == 12
    assert r.apply({"tipo": "soltar"})
    assert m["nivel"]["valor"] == 12 and "fijado" not in m["nivel"]


def test_manual_before_auto_is_not_a_correction():
    """Lo apuntado a mano antes de que haya lector no lo bloquea."""
    r = new_run()
    a = join(r, level=10)
    assert r.apply({"tipo": "datos", "pokemon": a, "nivel": 13}, "auto")
    assert r.mon(a)["nivel"]["valor"] == 13


def test_detected_faint_asks_first():
    r = new_run()
    a = join(r, origin="auto")
    r.apply({"tipo": "estado", "pokemon": a, "estado": "debilitado"}, "auto")
    assert r.s["dudas"] == [a] and r.lives == 5
    r.apply({"tipo": "sigue", "pokemon": a})
    assert not r.s["dudas"] and r.lives == 5
    r.apply({"tipo": "estado", "pokemon": a, "estado": "debilitado"}, "auto")
    assert not r.s["dudas"]                                 # no vuelve a preguntar lo mismo
    r.apply({"tipo": "estado", "pokemon": a, "estado": "vivo"}, "auto")
    r.apply({"tipo": "estado", "pokemon": a, "estado": "debilitado"}, "auto")
    r.apply({"tipo": "cae", "pokemon": a})
    assert r.lives == 4 and not r.s["dudas"]


def test_confirm_alone():
    r = new_run()
    r.s["confirmar_solo"] = True
    a = join(r, origin="auto")
    r.apply({"tipo": "estado", "pokemon": a, "estado": "debilitado"}, "auto")
    assert r.lives == 4 and r.mon(a)["estado"]["valor"] == state.FALLEN


def test_undo_of_an_automatic_fall_sticks():
    r = new_run()
    r.s["confirmar_solo"] = True
    a = join(r, origin="auto")
    down = {"tipo": "estado", "pokemon": a, "estado": "debilitado"}
    r.apply(down, "auto")
    r.undo()
    assert r.lives == 5 and not r.s["cementerio"]
    assert not r.apply(down, "auto") and r.lives == 5       # el lector insiste: ya no cuenta
    r.apply({**down, "estado": "vivo"}, "auto")
    r.apply(down, "auto")
    assert r.lives == 4                                     # pero una caída nueva sí


def test_lives_by_hand_do_not_block_automatic_ones():
    r = new_run()
    r.s["confirmar_solo"] = True
    a, b = join(r, origin="auto"), join(r, origin="auto")
    r.apply({"tipo": "estado", "pokemon": a, "estado": "debilitado"}, "auto")
    r.apply({"tipo": "vida", "cambio": 1})
    r.apply({"tipo": "estado", "pokemon": b, "estado": "debilitado"}, "auto")
    assert r.lives == 4


# --- archivo
def test_clean_repairs_nonsense():
    bad = {"version": 1, "tipo": 3, "vidas": {"total": "9", "quedan": {"valor": 50}},
           "equipo": [None, {"especie": {"valor": "25"}, "nivel": {"valor": 900}, "estado": 7}] * 9,
           "gimnasios": [{"nombre": "A" * 500, "conseguido": {"valor": 1}}] * 40,
           "dudas": ["x", 3], "cementerio": "no", "reglas": [{"texto": ""}, 4],
           "contadores": None, "ruleta": [], "rival": 2}
    s = state.clean(bad)
    assert s["vidas"]["total"] == 9 and s["vidas"]["quedan"]["valor"] == 9
    assert len(s["equipo"]) == 6 and s["equipo"][0]["nivel"]["valor"] == 100
    assert len(s["gimnasios"]) == 17 and len(s["gimnasios"][0]["nombre"]) == 60
    assert s["dudas"] == [] and s["cementerio"] == [] and s["reglas"] == []
    assert state.clean(json.loads(json.dumps(s))) == s      # limpiar lo limpio no lo cambia


@pytest.mark.parametrize("raw", [None, [], {}, {"version": "1"}, {"version": 99}])
def test_clean_refuses(raw):
    with pytest.raises(state.StateError):
        state.clean(raw)


@pytest.fixture
def disk(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PANEL_DIR", tmp_path / "panel")
    monkeypatch.setattr(store, "_open", {})
    game = types.SimpleNamespace(id="gba-rojo-1a", title="Rojo Fuego", platform="gba",
                                 entry=BY_KEY["firered"])
    return Config(tmp_path / "config.json"), game


def reopen(config, game):
    store._open.clear()
    return store.active(config, game, make=False)


def test_saved_at_once_and_reopened(disk):
    config, game = disk
    run, note = store.active(config, game)
    assert not note and run.s["gimnasios"][2]["nombre"] == "Teniente Surge"
    a = join(run)
    again, _ = reopen(config, game)
    assert again is not run and again.mon(a) and Config(config.path).game(game.id)["panel"]["run"]


def test_damaged_file_comes_back_from_the_copy(disk):
    config, game = disk
    run, _ = store.active(config, game)
    join(run, nick="Uno")
    join(run, nick="Dos")
    run.path.write_text('{"version": 1, "equi', encoding="utf-8")
    again, note = reopen(config, game)
    assert "recuperado" in note and len(again.s["equipo"]) == 1
    assert run.path.with_suffix(".dañado").exists()
    again.path.write_text("", encoding="utf-8")
    again.path.with_suffix(".bak").write_text("x", encoding="utf-8")
    lost, why = reopen(config, game)
    assert lost is None and "dañada" in why and again.path.exists()
    fresh, why = store.active(config, game)                 # y se puede seguir con una nueva
    assert fresh and why


def test_newer_version_is_left_alone(disk):
    config, game = disk
    run, _ = store.active(config, game)
    text = json.dumps({**run.s, "version": 99})
    run.path.write_text(text, encoding="utf-8")
    other, why = reopen(config, game)
    assert other is None and "más nueva" in why and run.path.read_text(encoding="utf-8") == text


def test_disk_full_keeps_playing(disk, monkeypatch):
    config, game = disk
    run, _ = store.active(config, game)

    def full(*_):
        raise OSError("sin sitio")
    monkeypatch.setattr(store, "_write", full)
    join(run)
    assert run.save_error and len(run.s["equipo"]) == 1
    monkeypatch.undo()


def test_several_runs_and_new_try(disk):
    config, game = disk
    run, _ = store.active(config, game)
    run.edit(lambda s: s["vidas"].update(total=3))
    run.apply({"tipo": "medalla", "gimnasio": 0})
    run.apply({"tipo": "cae", "pokemon": join(run)})
    second = store.next_try(run)
    assert second.s["contadores"]["intentos"]["valor"] == 2 and second.lives == 3
    assert not second.s["equipo"] and second.cap == 14 and run.s["terminado"]
    assert len(store.list_runs(game.id)) == 2
    store.delete(second)
    assert len(store.list_runs(game.id)) == 1
    assert list(run.path.parent.glob("*.borrado"))


def test_wheel_writes_in_the_same_state(disk):
    config, game = disk
    store.note_spin(config, game, "ganador", "Baya")
    assert not store.list_runs(game.id)                     # sin panel no se crea nada
    store.settings(config, game.id)["on"] = True
    run, _ = store.active(config, game)
    heard = []
    run.listeners.append(heard.append)
    store.note_spin(config, game, "ganador", "Baya")
    assert run.s["ruleta"]["nombre"] == "Baya" and heard[0]["tipo"] == "ruleta"


def test_games_data():
    names = games.species()
    assert len(names) == 1026 and names[25] == "Pikachu" and names[1025] == "Pecharunt"
    assert games.find_species("flabebe") == [669] and games.find_species("25") == [25]
    assert games.find_species("mew")[0] == 151 and games.find_species("  ") == []
    for key in ("ruby", "sapphire", "emerald", "firered", "leafgreen"):
        caps = [g["limite"] for g in games.gyms(key)]
        assert len(caps) == 9 and caps == sorted(caps)
    assert len(games.gyms("inventado")) == 8 and games.blank_gyms(40).__len__() == 16


# --- los límites siguen los niveles del randomizado
SWORD = [20, 24, 27, 36, 38, 42, 46, 48, 65]


def rom(key, percent=None, **kw):
    e = BY_KEY[key]
    values = {} if percent is None else {"TrainersLevelModifier": percent}
    return types.SimpleNamespace(id=f"rnd-{key}", title=e.title, platform=e.platform, entry=e,
                                 randomized=True, rando={"values": values}, **kw)


def caps(run):
    return [g["limite"] for g in run.s["gimnasios"]]


def test_levels_round_like_each_randomizer():
    from pokedex import swsh
    scale = next(v.scale for v in vars(swsh).values() if isinstance(v, type) and hasattr(v, "scale"))
    for pct in range(-50, 101):
        for level in range(1, 101):
            assert games.trainer_level("sword", level, pct) == scale(level, pct)
    assert games.trainer_level("sword", 24, 20) == 28 and games.trainer_level("firered", 24, 20) == 29
    assert games.trainer_level("x", 21, 50) == 32                             # los medios, hacia arriba
    assert games.trainer_level("x", 68, 100) == 100 and games.trainer_level("x", 1, -50) == 1


def test_totems_keep_their_level_and_caps_never_go_down():
    plain, more = games.gyms("sun"), games.gyms("sun", 20)
    for pct in (-50, -20, 20, 50, 100):
        levels = [g["limite"] for g in games.gyms("sun", pct)]
        assert levels == sorted(levels)
    assert plain[0]["tipo"] == "prueba" and more[0]["limite"] == plain[0]["limite"]
    assert plain[1]["limite"] == 15 and more[1]["limite"] == 18
    assert [g["limite"] for g in games.gyms("sun")] == [g["limite"] for g in plain]   # no se tocan


@pytest.mark.parametrize("rando", [{}, None, {"values": None}, {"values": {"TrainersLevelModifier": "x"}},
                                   {"values": {"TrainersLevelModifier": None}}, []])
def test_unknown_percent_is_zero(rando):
    game = rom("sword")
    game.rando = rando
    assert games.percent_of(game) == 0


def test_new_run_and_next_try_carry_the_levels(disk):
    config, _ = disk
    run, _ = store.active(config, rom("sword", 20))
    assert caps(run) == [24, 28, 32, 43, 45, 50, 55, 57, 78] and run.cap == 24
    run.s["gimnasios"][0]["limite"] = 22
    again = store.next_try(run)
    again.follow_levels(20)
    assert caps(again)[:2] == [22, 28]


def test_old_run_catches_up_but_what_you_changed_stays(disk):
    config, _ = disk
    run, _ = store.active(config, rom("sword"))
    del run.s["limite"]["niveles"]                       # como las guardaba la 1.9.8
    run.s["gimnasios"][1]["limite"] = 30
    run.s["gimnasios"][0]["conseguido"] = state.fact(True)
    run._store()
    run, _ = reopen(config, rom("sword", 20))
    assert caps(run) == [24, 30, 32, 43, 45, 50, 55, 57, 78]
    assert run.s["gimnasios"][0]["conseguido"]["valor"] and not run.can_undo
    run.s["gimnasios"][2]["limite"] = SWORD[2]           # a propósito, el del juego original
    run._store()
    run, _ = reopen(config, rom("sword", 20))
    assert caps(run)[2] == SWORD[2]


def test_own_list_is_left_alone(disk):
    config, _ = disk
    run, _ = store.active(config, rom("sword"))
    run.s["gimnasios"] = [{**state.new_gym(g), "limite": 20} for g in games.blank_gyms(8)]
    run._store()
    run, _ = reopen(config, rom("sword", 50))
    assert caps(run) == [20] * 8
