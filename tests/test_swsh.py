"""Randomizer de Espada/Escudo. tests/data/swsh_prueba.zip son datos inventados (hechos con
flatc): estadísticas, tipos, evoluciones y movimientos al azar. No lleva archivos del juego."""
import json
import struct
import time
import zipfile
from pathlib import Path

import pytest

from pokedex import randomizer as rnd
from pokedex import romscan, swsh, switch
from pokedex.gfformats import Flat, GFPack, lz4_decode, lz4_store

FIXTURE = Path(__file__).parent / "data" / "swsh_prueba.zip"


@pytest.fixture(scope="module")
def romfs(tmp_path_factory):
    d = tmp_path_factory.mktemp("romfs")
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(d)
    return d


def options(preset, **more):
    return {**rnd.default_values(), **rnd.PRESETS[preset], **more}


def quiet(_text):
    pass


def test_lz4():
    for n in (0, 5, 14, 15, 16, 269, 270, 271, 5000):
        data = bytes(k % 251 for k in range(n))
        assert lz4_decode(lz4_store(data), n) == data
    # «abcabcabcabc» con una copia solapada, como lo haría un compresor de verdad
    assert lz4_decode(b"\x35abc\x03\x00", 12) == b"abc" * 4


def test_put_adds_missing_field(romfs):
    fb = Flat(GFPack((romfs / swsh.TABLES).read_bytes()).read("encount_symbol_t.bin"))
    sub = fb.deref(fb.refs(fb.deref(fb.refs(fb.root(), 1)[0]), 1)[0])
    ref = next(r for r in fb.refs(sub, 2) if not fb.slot(fb.deref(r), 2))     # sin campo Form
    prob = fb.get(fb.deref(ref), 0, "B")
    fb.put(ref, swsh.SLOT, {1: 25, 2: 3})
    t = fb.deref(ref)
    assert (fb.get(t, 0, "B"), fb.get(t, 1, "i"), fb.get(t, 2, "B")) == (prob, 25, 3)


@pytest.mark.parametrize("preset", list(rnd.PRESETS))
def test_same_seed_same_result(romfs, preset):
    a = swsh.Randomizer(romfs, swsh.SHIELD, 5, options(preset, SwitchRaids=True), quiet).run()
    b = swsh.Randomizer(romfs, swsh.SHIELD, 5, options(preset, SwitchRaids=True), quiet).run()
    c = swsh.Randomizer(romfs, swsh.SHIELD, 6, options(preset, SwitchRaids=True), quiet).run()
    assert a == b != c


def test_story_bosses_and_gigantamax_are_kept(romfs):
    out = swsh.Randomizer(romfs, swsh.SHIELD, 1, options("Caos total"), quiet).run()
    fb = Flat(out[swsh.STATIC])
    kinds = [fb.get(fb.deref(r), 17, "i") for r in fb.refs(fb.root(), 0)]
    assert kinds[:3] == [888, 889, 890]
    team = out["bin/trainer/trainer_poke/trainer_poke_132.bin"]
    assert team[9] and struct.unpack_from("<H", team, 12)[0] in swsh.GMAX


def test_old_version_is_rejected(romfs, tmp_path):
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(tmp_path)
    f = tmp_path / swsh.PERSONAL
    f.write_bytes(f.read_bytes()[:0xB0 * 1000])
    with pytest.raises(swsh.SwshError, match="1.3.2"):
        swsh.check(tmp_path)
    (tmp_path / swsh.GIFT).unlink()
    with pytest.raises(swsh.SwshError, match="Faltan"):
        swsh.check(tmp_path)


def test_ryujinx_update_and_mod(tmp_path):
    exe = tmp_path / "Ryujinx" / "Ryujinx.exe"
    (exe.parent / "portable").mkdir(parents=True)
    exe.write_bytes(b"MZ")
    roms = tmp_path / "roms"
    roms.mkdir()
    (roms / "Pokemon Shield (Update 1.3.0)[01008DB008C2C800][v393216].nsp").write_bytes(b"x")
    new = roms / "Pokemon Shield (Update 1.3.2)[01008DB008C2C800][v458752].nsp"
    new.write_bytes(b"x")
    (roms / "Pokemon Sword (Update)[0100ABF008968800][v999999].nsp").write_bytes(b"x")
    assert switch.find_update(roms, swsh.SHIELD) == new
    assert not switch.has_update(exe, swsh.SHIELD)
    assert switch.use_update(exe, swsh.SHIELD, new) and switch.has_update(exe, swsh.SHIELD)
    assert not switch.use_update(exe, swsh.SHIELD, new)
    # Mods: solo se toca el de PokeLauncher
    mine = switch.mod_dir(exe, swsh.SHIELD).with_name("Otro mod")
    mine.mkdir(parents=True)
    pack = tmp_path / "Escudo - Random 1.pkmod"
    swsh.write_pack(pack, {"bin/a.bin": b"1"}, swsh.SHIELD)
    switch.set_mod(exe, swsh.SHIELD, pack)
    assert (switch.mod_dir(exe, swsh.SHIELD) / "romfs/bin/a.bin").read_bytes() == b"1"
    switch.set_mod(exe, swsh.SHIELD, None)
    assert not switch.mod_dir(exe, swsh.SHIELD).exists() and mine.exists()


def test_scan_switch(tmp_path):
    for n in ("Pokemon Shield.xci", "Pokemon Shield[01008DB008C2C000][US][v0].nsp",
              "Pokemon Shield (Update 1.3.2)[01008DB008C2C800][v458752].nsp",
              "Pokemon Shield [DLC][01008DB008C2D001][v0].nsp", "Escudo - Random 1.pkmod"):
        (tmp_path / n).write_bytes(b"x")
    games = romscan.scan(tmp_path)
    assert [g.rom_path.name for g in games] == ["Pokemon Shield.xci"]
    assert rnd.is_swsh(games[0]) and rnd.can_randomize(games[0])


def test_from_the_app(romfs, tmp_path, monkeypatch):
    """Todo seguido: pestaña Randomizar -> Randomizadas -> Jugar."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from pokedex.config import Config
    from pokedex.ui import main_window, switch_dialogs, theme
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    monkeypatch.setattr(switch, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(rnd, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(main_window.MainWindow, "check_leftovers", lambda self: None)
    swsh.import_data(romfs, switch.data_dir(swsh.SHIELD))
    exe = tmp_path / "Ryujinx" / "Ryujinx.exe"
    system = exe.parent / "portable" / "system"
    system.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    (system / "prod.keys").write_text("a = b")
    (exe.parent / "portable/bis/system/Contents/registered/x.nca").mkdir(parents=True)
    roms = tmp_path / "roms"
    roms.mkdir()
    (roms / "Pokemon Shield.xci").write_bytes(b"x")
    (roms / "Pokemon Shield (Update 1.3.2)[01008DB008C2C800][v458752].nsp").write_bytes(b"x")
    (tmp_path / "rnd").mkdir()          # si no existe, la configuración vuelve a la de siempre
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"roms_dir": str(roms), "random_dir": str(tmp_path / "rnd"),
                               "backups_dir": str(tmp_path / "bk"), "update_check": False,
                               "emulators": {"switch": {"path": str(exe), "args": "{rom}"}}}))
    w = main_window.MainWindow(Config(cfg))
    page = w.rando_page
    assert page.current_game().title == "Pokémon Escudo"
    assert page.rows["SwitchRaids"].isEnabled() and not page.rows["TmsMod"].isEnabled()
    page.start()
    end = time.time() + 60
    while page.busy() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert page.last_output and page.last_output.endswith(".pkmod"), page.log.toPlainText()
    made = next(g for g in w.games if g.randomized)
    assert made.title == "Pokémon Escudo" and made.title_id == swsh.SHIELD
    assert switch_dialogs.prepare_launch(w, made) == roms / "Pokemon Shield.xci"
    assert (switch.mod_dir(exe, swsh.SHIELD) / "romfs" / swsh.TABLES).is_file()
    original = next(g for g in w.games if not g.randomized)
    assert switch_dialogs.prepare_launch(w, original) == original.rom_path
    assert not switch.mod_dir(exe, swsh.SHIELD).exists()
    w._updating = True
    w.close()
