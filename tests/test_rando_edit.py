"""Ver y editar las opciones de una ROM randomizada: qué cambia, y que nunca se pierda la de antes."""
import json
import sys
import zipfile
from pathlib import Path

import pytest
from test_core import _cartridge
from test_swsh import FIXTURE, quiet

from pokedex import rando_edit, romscan, swsh
from pokedex import randomizer as rnd


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    from pokedex.ui import theme
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    return a


@pytest.fixture(scope="module")
def romfs(tmp_path_factory):
    d = tmp_path_factory.mktemp("romfs")
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(d)
    return d


BASE = {"SpeciesTypesMod": "COMPLETELY_RANDOM", "BaseStatisticsMod": "RANDOM", "AbilitiesMod": "RANDOMIZE",
        "MovesetsMod": "COMPLETELY_RANDOM", "TmsHmsCompatibilityMod": "COMPLETELY_RANDOM", "EvolutionsMod": "RANDOM",
        "RandomizeMovePowers": True, "RandomizeMoveTypes": True, "RandomizeWildPokemon": True,
        "TrainersMod": "RANDOM", "ShopItemsMod": "RANDOM"}


@pytest.mark.parametrize("more, changed", [
    ({}, set()),
    ({"TrainersLevelModifier": 20}, {"trainers"}),
    ({"RandomizeWildPokemon": False}, {"wild"}),
    ({"StartersMod": "COMPLETELY_RANDOM"}, {"gifts"}),
    ({"RandomizeMovePowers": False}, {"moves"}),
    ({"AbilitiesMod": "UNCHANGED"}, {"abilities"}),
    ({"ShopItemsMod": "UNCHANGED", "FieldItemsMod": "RANDOM"}, {"shops", "items"}),
])
def test_editing_changes_only_what_you_touch(romfs, more, changed):
    values = {**rnd.default_values(), **BASE}
    first = swsh.Randomizer(romfs, swsh.SHIELD, 9, values, quiet)
    before = first.run()
    after = swsh.Randomizer(romfs, swsh.SHIELD, 9, {**values, **more}, quiet, starts=first.starts).run()
    assert set(swsh.differences(romfs, before, after)) == changed
    # Una segunda edición parte también de la primera vez: al volver a lo de antes, sale lo de antes
    assert swsh.Randomizer(romfs, swsh.SHIELD, 9, values, quiet, starts=first.starts).run() == before


def test_edit_from_the_command_line(romfs, tmp_path, capsys):
    from pokedex import swsh_cli
    values = {**rnd.default_values(), **BASE}
    now, out, options = tmp_path / "a.pkmod", tmp_path / "b.pkmod", tmp_path / "o.json"

    def go(target, content):
        options.write_text(json.dumps(content), encoding="utf-8")
        assert swsh_cli.main([str(romfs), swsh.SHIELD, str(target), "9", str(options)]) == 0
        return capsys.readouterr().out
    assert "CHANGES" not in go(now, values)
    text = go(out, {"values": {**values, "WildLevelModifier": 10}, "first": values, "current": str(now)})
    line = next(x for x in text.splitlines() if x.startswith("CHANGES="))
    assert set(rando_edit.parse_changes(line[8:])) == {"wild"}


def made(tmp_path, values, **more):
    """Una randomizada de Rojo Fuego ya creada, con su partida al lado."""
    base = _cartridge(tmp_path, "firered")
    folder = tmp_path / "random"
    folder.mkdir()
    rom = folder / "Rojo Fuego - Random 5.gba"
    rom.write_bytes(b"vieja")
    Path(f"{rom}.log").write_text("log viejo")
    rom.with_suffix(".sav").write_bytes(b"partida")
    rnd.write_sidecar(rom, base, 5, "Suave", values, "CADENA1")
    g = romscan.Game(id="rnd-x", title=base.title, platform="gba", rom_path=rom, gen=3, entry=base.entry, randomized=True,
                     rando={**rnd.read_sidecar(rom), **more})
    return base, g


def test_replace_and_go_back(tmp_path):
    base, g = made(tmp_path, {"RandomizeWildPokemon": True})
    rom = g.rom_path

    def edit(content, values, string):
        new = tmp_path / "otro" / rom.name
        new.parent.mkdir(exist_ok=True)
        new.write_bytes(content)
        rando_edit.write_sidecar(new, g, base, "Personalizado", values, string)
        rando_edit.replace(rom, new)
        g.rando = rnd.read_sidecar(rom)
        assert not new.exists()
    edit(b"nueva", {"ShopItemsMod": "RANDOM"}, "CADENA2")
    assert rom.read_bytes() == b"nueva" and rom.with_suffix(".sav").read_bytes() == b"partida"
    assert g.rando["seed"] == 5 and g.rando["values"] == {"ShopItemsMod": "RANDOM"} and rando_edit.edited_text(g.rando)
    assert g.rando["first"] == {"values": {"RandomizeWildPokemon": True}, "settings_string": "CADENA1"}
    edit(b"tercera", {}, "CADENA3")
    assert g.rando["first"]["settings_string"] == "CADENA1"          # siempre la primera de todas
    rando_edit.go_back(rom)
    assert rom.read_bytes() == b"nueva" and rnd.read_sidecar(rom)["settings_string"] == "CADENA2"
    rando_edit.go_back(rom)                                          # y volver atrás también se deshace
    assert rom.read_bytes() == b"tercera"
    # la de antes no sale en la biblioteca
    assert [x.name for x in rom.parent.iterdir() if x.suffix == ".gba"] == [rom.name]
    assert len(romscan.scan_randomized(rom.parent)) == 1


@pytest.mark.parametrize("fail_at", range(6))
def test_a_failure_leaves_everything_as_it_was(tmp_path, monkeypatch, fail_at):
    base, g = made(tmp_path, {"RandomizeWildPokemon": True})
    new = tmp_path / g.rom_path.name
    new.write_bytes(b"nueva")
    Path(f"{new}.log").write_text("log nuevo")
    rando_edit.write_sidecar(new, g, base, "Suave", {}, "CADENA2")
    files = {p.name: p.read_bytes() for p in g.rom_path.parent.iterdir()}
    real, calls = rando_edit.os.replace, []

    def broken(a, b):
        calls.append(a)
        if len(calls) == fail_at + 1:
            raise PermissionError("abierto por otro programa")
        real(a, b)
    monkeypatch.setattr(rando_edit.os, "replace", broken)
    monkeypatch.setattr(rando_edit.shutil, "move", lambda a, b: real(a, b))
    with pytest.raises(OSError):
        rando_edit.replace(g.rom_path, new)
    assert {p.name: p.read_bytes() for p in g.rom_path.parent.iterdir()} == files


def test_describe_and_changes(tmp_path):
    base = _cartridge(tmp_path, "firered")
    values = {**rnd.default_values(), "StartersMod": "CUSTOM", "Starter1": 25, "LimitGens": [1, 3], "FASTEST_TEXT": True,
              "TrainersLevelModifier": 10, "BattleStyleMode": "DOUBLE_BATTLE", "FORCE_CHALLENGE_MODE": True}
    text = json.dumps(rando_edit.describe(values, base), ensure_ascii=False)
    for bit in ("Pikachu", "1.ª, 3.ª", "+10 %", "Texto lo más rápido posible"):
        assert bit in text
    assert "Modo Desafío" not in text                                # no existe en este juego: no se aplicó
    assert rando_edit.option_changes(values, {**values, "FORCE_CHALLENGE_MODE": False}, base) == []
    [(opt, a, b)] = rando_edit.option_changes(values, {**values, "TrainersLevelModifier": 0}, base)
    assert (opt.key, a, b) == ("TrainersLevelModifier", "+10 %", "0 %")
    assert set(rando_edit.unknown_options({"OpcionDelFuturo": 3, "TmsMod": "RARO", "Apagada": False})) \
        == {"OpcionDelFuturo", "TmsMod"}
    assert rando_edit.describe({"LimitGens": "roto"}, base) == []
    assert rando_edit.TEAM_OPTIONS | rando_edit.ONLY_NEW_GAME <= set(rnd.ALL_OPTS)


def test_original_moved_or_in_another_language(tmp_path):
    base, g = made(tmp_path, {})
    other = _cartridge(tmp_path, "firered", "E")
    g.rom_path.write_bytes(base.rom_path.read_bytes())
    assert rando_edit.original_of(g, [other, base]) is base
    g.rando["base_rom"] = "ya no está"
    assert rando_edit.original_of(g, [other, base]) is base
    assert rando_edit.original_of(g, [other]) is None


def test_command(tmp_path, monkeypatch):
    base, g = made(tmp_path, {"RandomizeWildPokemon": True})
    monkeypatch.setattr(rnd, "find_tools", lambda _c: (Path("java"), Path("x.jar"), ""))
    out = tmp_path / "nueva.gba"
    _p, args, _d = rando_edit.build_command(None, base, g, out, {"RandomizeWildPokemon": False})
    at = args.index("edit")
    assert args[at + 1:at + 6] == [str(base.rom_path), str(out), "5", str(g.rom_path), "CADENA1"] and "=" in args[at + 6]
    _p, args, _d = rando_edit.build_command(None, base, g, out, None, "CADENA9")
    at = args.index("editstring")
    assert args[at + 3:] == ["5", str(g.rom_path), "CADENA1", "CADENA9"]


@pytest.mark.parametrize("accept", [True, False])
def test_edit_from_the_page(app, tmp_path, monkeypatch, accept):
    from PySide6.QtCore import QElapsedTimer

    from pokedex.config import Config
    from pokedex.ui import rando_page
    values = {**rnd.default_values(), "RandomizeWildPokemon": True, "FASTEST_TEXT": True}
    base, g = made(tmp_path, values)
    page = rando_page.RandomizerPage(Config(tmp_path / "config.json"))
    page.set_games([_cartridge(tmp_path, "crystal"), base])
    assert page.edit(g, base)
    assert page.current_game() is base and page.values()["RandomizeWildPokemon"] and page.seed_edit.text() == "5"
    assert not page.seed_row.isEnabled() and page.go_btn.text() == "Aplicar a esta ROM"
    monkeypatch.setattr(rando_edit, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(rnd, "find_tools", lambda _c: ("java", "jar", ""))
    out = rando_edit.output_path(g)
    code = f"open({str(out)!r},'wb').write(b'nueva');print('SETTINGS_STRING=CADENA2');print('CHANGES=shops:3')"
    monkeypatch.setattr(rando_edit, "build_command", lambda *_a: (sys.executable, ["-c", code], str(tmp_path)))
    told = []
    monkeypatch.setattr(rando_page.QMessageBox, "information", lambda *a: told.append(a[2]))
    page.start()                                                     # sin tocar nada no hace nada
    assert told and not page.busy()
    page.widgets["ShopItemsMod"].setCurrentIndex(1)
    seen = []

    def apply(_made, _base, new, changed, parts, _preset, vals, string):
        seen.append(([o.key for o, _a, _b in changed], parts, string, vals["ShopItemsMod"], new.read_bytes()))
        return accept
    page.apply_edit = apply
    page.start()
    clock = QElapsedTimer()
    clock.start()
    while page.busy() and clock.elapsed() < 20000:
        app.processEvents()
    assert seen == [(["ShopItemsMod"], {"shops": 3}, "CADENA2", "SHUFFLE", b"nueva")]
    assert not out.exists() and g.rom_path.read_bytes() == b"vieja"
    assert bool(page.editing) != accept and (page.go_btn.text() == "Randomizar") == accept
    page.game_list.setCurrentIndex(page.game_model.index(0))         # cambiar de juego: deja de editar
    assert not page.editing and page.seed_row.isEnabled() and page.edit_note.isHidden()
    page.close()


def test_apply_dialog_says_if_your_team_changes(app, tmp_path):
    from pokedex.ui.rando_view import ApplyDialog
    values = {**rnd.default_values(), "TrainersMod": "RANDOM"}
    base, g = made(tmp_path, values)

    def look(parts, **more):
        d = ApplyDialog(g, rando_edit.option_changes(values, {**values, **more}, base), parts)
        text = " ".join(x.text() for x in d.findChildren(rando_page_label()))
        return d.safe, text
    safe, text = look({"trainers": 40}, TrainersLevelModifier=20)
    assert safe and "se quedan como están" in text and "Equipos de los entrenadores" in text
    safe, text = look({"stats": 380}, BaseStatisticsMod="RANDOM")
    assert not safe and "Estadísticas base" in text and "No lo has tocado tú" not in text
    safe, text = look({"stats": 3, "trainers": 1}, TrainersLevelModifier=20)
    assert not safe and "No lo has tocado tú" in text
    assert not look(None, TrainersLevelModifier=20)[0]


def rando_page_label():
    from PySide6.QtWidgets import QLabel
    return QLabel


def test_window_applies_and_goes_back(app, tmp_path, monkeypatch):
    from pokedex.config import Config
    from pokedex.ui import game_actions
    from pokedex.ui.main_window import MainWindow
    base, g = made(tmp_path, {**rnd.default_values(), "RandomizeWildPokemon": True})
    cfg = Config(tmp_path / "config.json")
    cfg["random_dir"] = str(g.rom_path.parent)
    cfg["roms_dir"], cfg["backups_dir"] = "", str(tmp_path / "copias")
    monkeypatch.setattr(MainWindow, "first_guide", lambda self: None)
    w = MainWindow(cfg)
    monkeypatch.setattr(game_actions.ApplyDialog, "exec", lambda self: 1)
    monkeypatch.setattr(game_actions.QMessageBox, "question", lambda *_a: game_actions.QMessageBox.Yes)
    w._select_path(str(g.rom_path))
    mine = w.current
    assert mine and mine.randomized
    new = tmp_path / "nueva" / g.rom_path.name
    new.parent.mkdir()
    new.write_bytes(b"nueva")
    assert w.apply_rando_edit(mine, base, new, [], {}, "Personalizado", {"ShopItemsMod": "RANDOM"}, "C2")
    from pokedex import saves
    assert g.rom_path.read_bytes() == b"nueva" and [b.reason for b in saves.list_backups(mine, cfg)] == ["editar"]
    w._select_path(str(g.rom_path))
    assert w.current.id == mine.id                                   # la misma: su panel y su locke siguen
    w.undo_rando_edit()
    assert g.rom_path.read_bytes() == b"vieja"
    w.close()


def test_colors_only_say_so(app, tmp_path):
    from PySide6.QtWidgets import QLabel

    from pokedex.ui.rando_view import ApplyDialog
    base, g = made(tmp_path, {})
    changed = rando_edit.option_changes({}, {"ShopItemsMod": "RANDOM"}, base)

    def text(parts):
        dialog = ApplyDialog(g, changed, parts)
        return " ".join(x.text() for x in dialog.findChildren(QLabel))
    assert "solo el aspecto" in text({"palettes": 3, "shops": 1})
    assert "solo el aspecto" not in text({"palettes": 3, "stats": 1}) and "quedan como est" in text({"shops": 1})


def test_the_whole_list_is_read(app):
    from pokedex.ui.widgets import Combo
    c = Combo()
    c.addItems(["Uno", "Una opción con un nombre bastante más largo que el desplegable"])
    c.setFixedWidth(120)
    c.showPopup()
    assert c.view().width() >= c.view().fontMetrics().horizontalAdvance(c.itemText(1)) + 24
    c.hidePopup()


def test_names_are_only_what_you_see(app, tmp_path, monkeypatch):
    """Ponerle nombre no toca el archivo ni el identificador: de ellos cuelgan la partida, las copias y el locke."""
    from pokedex import saves
    from pokedex.config import Config
    from pokedex.ui import game_actions, main_window, rando_view
    (tmp_path / "roms").mkdir()
    folder = tmp_path / "rnd"
    folder.mkdir()
    for n in (1, 2):
        rom = folder / f"Escudo - Random {n}.pkmod"
        rom.write_bytes(b"x")
        Path(str(rom) + ".rando.json").write_text(json.dumps({"base_title": "Pokémon Escudo", "seed": n}), encoding="utf-8")
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"roms_dir": str(tmp_path / "roms"), "random_dir": str(folder), "update_check": False,
                               "backups_dir": str(tmp_path / "bk")}))
    w = main_window.MainWindow(Config(cfg))
    w.tabbar.setCurrentIndex(1)
    g = w._select_path(str(folder / "Escudo - Random 2.pkmod"))
    files, before = sorted(folder.iterdir()), (g.id, saves.game_backup_dir(g, w.config))
    monkeypatch.setattr(game_actions, "ask_name", lambda _w, name: "Reto de Ana & Leo")
    w.rename_random()
    assert w.current is g and w.d_title.text() == "Reto de Ana & Leo" and "Escudo" in w.d_sub.text()
    w = main_window.MainWindow(Config(cfg))                          # y sigue ahí al volver a abrir
    w.tabbar.setCurrentIndex(1)
    w.search.setText("ana")
    assert [x.name for x in w.model.games] == ["Reto de Ana & Leo"]
    g = w.model.games[0]
    assert sorted(folder.iterdir()) == files and g.title == "Pokémon Escudo"
    assert before == (g.id, saves.game_backup_dir(g, w.config))
    w.search.clear()
    w._select_path(str(g.rom_path))
    monkeypatch.setattr(game_actions, "ask_name", lambda *_a: None)  # cancelar no cambia nada
    w.rename_random()
    assert w.current.name == "Reto de Ana & Leo"
    monkeypatch.setattr(game_actions, "ask_name", lambda *_a: "")    # vacío: vuelve a salir la semilla
    w.rename_random()
    assert not w.current.name and w.d_title.text() == "Escudo"
    monkeypatch.setattr(rando_view.QInputDialog, "getText", lambda *_a: ("  <b>Mi   reto</b>  ", True))
    assert rando_view.ask_name(None, "") == "bMi reto/b"
    page = w.rando_page
    page.names = {"a": "Escudo random 1", "b": "Otro"}
    assert page._suggest_name(g, folder / "c.pkmod") == "Escudo random 2" and page._suggest_name(g, "b") == "Otro"
