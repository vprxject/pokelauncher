"""Randomizer de Espada/Escudo. tests/data/swsh_prueba.zip son datos inventados (hechos con
flatc): estadísticas, tipos, evoluciones y movimientos al azar. No lleva archivos del juego."""
import json
import shutil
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


def run(romfs, **values):
    r = swsh.Randomizer(romfs, swsh.SHIELD, 3, {**rnd.default_values(), **values}, quiet)
    return r, r.run()


def test_moves_change_but_not_struggle_or_max(romfs):
    r, out = run(romfs, RandomizeMovePowers=True, RandomizeMoveTypes=True, RandomizeMoveAccuracies=True)
    before = {f.name: f.read_bytes() for f in (romfs / "bin/pml/waza").iterdir()}
    kinds = set()
    for name, data in ((Path(k).name, v) for k, v in out.items() if "/waza/" in k):
        a, b = Flat(before[name]), Flat(data)
        ra, rb = a.root(), b.root()
        assert b.get(rb, 1, "I") not in (swsh.STRUGGLE, *swsh.MAX_MOVES)
        kinds.add(b.get(rb, 3, "B"))
        assert bool(a.get(ra, 6, "B")) == bool(b.get(rb, 6, "B"))         # los de estado, sin potencia
        for f, fmt in enumerate(swsh.WAZA):
            if f not in (3, 6, 7):
                assert a.get(ra, f, fmt) == b.get(rb, f, fmt), (name, f)
    assert kinds == set(range(18))
    # y los movimientos por tipo usan los tipos nuevos
    assert r.moves()[33][0] == Flat(out["bin/pml/waza/waza0033.bin"]).get(
        Flat(out["bin/pml/waza/waza0033.bin"]).root(), 3, "B")


@pytest.mark.parametrize("extra", [{}, {"EvosSimilarStrength": True, "EvosSameTyping": True}])
def test_random_evolutions_never_loop(romfs, extra):
    r, out = run(romfs, EvolutionsMod="RANDOM", ChangeImpossibleEvolutions=True, **extra)
    assert sum("/evolution/" in k for k in out) > 100
    plain = swsh.Randomizer(romfs, swsh.SHIELD, 3, {}, quiet)
    assert {k: len(v) for k, v in r.next.items()} == {k: len(v) for k, v in plain.next.items()}
    for start in r.next:
        todo, seen = [start], set()
        while todo:
            for sp, _lv in r.next.get(todo.pop(), []):
                assert sp != start and sp not in swsh.FIXED_BOSSES and r.p.present(sp)
                if sp not in seen:
                    seen.add(sp)
                    todo.append(sp)


@pytest.mark.parametrize("scope", ["ALL", "BOSS"])
def test_double_battles(romfs, scope):
    _r, out = run(romfs, BattleStyleMode="DOUBLE_BATTLE", BattleStyleScope=scope)
    changed = {k: v for k, v in out.items() if "/trainer_data/" in k}
    assert changed
    ids = {int(k[-7:-4]) for k in changed}
    assert ids <= swsh.IMPORTANT if scope == "BOSS" else ids - swsh.IMPORTANT
    for k, v in changed.items():
        poke = k.replace("trainer_data", "trainer_poke")
        team = out.get(poke) or (romfs / poke).read_bytes()
        assert v[2] == swsh.DOUBLE and len(team) // 0x20 >= 2
        assert k not in out or v[3] - (romfs / k).read_bytes()[3] == (
            len(team) - len((romfs / poke).read_bytes())) // 0x20


def test_double_battles_with_the_rival(romfs, tmp_path):
    """Paul es boss por su clase. Su primer combate y los combates múltiples no cambian."""
    romfs = Path(shutil.copytree(romfs, tmp_path / "romfs"))
    folder = romfs / "bin/trainer"
    for tid, kind, level in ((4, 188, 9), (7, 7, 9), (8, 7, 5), (156, 7, 20)):
        f = folder / f"trainer_data/trainer_data_{tid:03d}.bin"
        f.write_bytes(struct.pack("<HBB", kind, 0, 1) + f.read_bytes()[4:])
        team = bytearray(0x20)
        struct.pack_into("<HH", team, 10, level, 25)
        (folder / f"trainer_poke/trainer_poke_{tid:03d}.bin").write_bytes(team)
    _r, out = run(romfs, BattleStyleMode="DOUBLE_BATTLE", BattleStyleScope="BOSS",
                  RandomizeHeldItemsForBossTrainerPokemon=True)
    done = {tid for tid in (4, 7, 8, 156) if f"bin/trainer/trainer_data/trainer_data_{tid:03d}.bin" in out}
    assert done == {7}
    assert len(out["bin/trainer/trainer_poke/trainer_poke_007.bin"]) == 0x40
    assert "bin/trainer/trainer_poke/trainer_poke_004.bin" not in out


def ground(data):
    """(bolas rojas, MT, escondidos, el resto) de la zona de prueba, con sus cantidades."""
    fb = Flat(GFPack(data).read("a_0202.bin"))
    zone = fb.deref(fb.refs(fb.root(), 0)[0])
    red, tms, other = [], [], []
    for r in fb.refs(zone, 6):
        t = fb.child(fb.deref(r), 0)
        s, n = fb.vector(t, 2)
        name = bytes(fb.b[s:s + n])
        item = (struct.unpack_from("<Q", fb.b, fb.vector(t, 6)[0])[0], fb.u32(fb.vector(t, 7)[0]))
        (red if name == swsh.RED_BALL else tms if name == swsh.TM_BALL else other).append(item)
    hidden = [(fb.get(fb.deref(c), 0, "Q"), fb.get(fb.deref(c), 2, "i"))
              for r in fb.refs(zone, 19) for c in fb.refs(fb.child(fb.deref(r), 0), 2)]
    return red, tms, hidden, other


@pytest.mark.parametrize("mode", ["SHUFFLE", "RANDOM", "RANDOM_EVEN"])
def test_field_items(romfs, mode):
    _r, out = run(romfs, FieldItemsMod=mode)
    was, now = ground((romfs / swsh.PLACEMENT).read_bytes()), ground(out[swsh.PLACEMENT])
    assert was[3] == now[3] == [(77, 1)]                         # los objetos clave no se tocan
    assert was[1] != now[1] and sorted(was[1]) == sorted(now[1])  # todas las MT siguen estando
    for a, b in ((was[0], now[0]), (was[2], now[2])):
        assert a != b and set(b) <= set(a)
        assert mode != "SHUFFLE" or sorted(a) == sorted(b)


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
    from pokedex.ui import rando_page
    asked = []
    monkeypatch.setattr(rando_page, "ask_name", lambda _w, name: asked.append(name) or "Reto de Ana")
    page.start()
    end = time.time() + 60
    while page.busy() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert page.last_output and page.last_output.endswith(".pkmod"), page.log.toPlainText()
    made = next(g for g in w.games if g.randomized)
    assert made.title == "Pokémon Escudo" and made.title_id == swsh.SHIELD
    assert asked == ["Escudo random 1"] and made.name == "Reto de Ana" and "Random" in made.rom_path.name
    w.config["graphics"] = {"switch_level": "alto"}
    assert switch_dialogs.prepare_launch(w, made) == roms / "Pokemon Shield.xci"
    own = switch.root(exe) / "games" / swsh.SHIELD.lower() / "Config.json"
    assert json.loads(own.read_text(encoding="utf-8"))["res_scale"] == 3
    assert (switch.mod_dir(exe, swsh.SHIELD) / "romfs" / swsh.TABLES).is_file()
    original = next(g for g in w.games if not g.randomized)
    assert switch_dialogs.prepare_launch(w, original) == original.rom_path
    assert not switch.mod_dir(exe, swsh.SHIELD).exists()
    w._updating = True
    w.close()
