"""Imagen de Espada y Escudo: configuración por juego de Ryujinx."""
import json

import pytest

from pokedex import switch, switch_graphics as sg, swsh


@pytest.fixture
def exe(tmp_path):
    e = tmp_path / "Ryujinx" / "Ryujinx.exe"
    (e.parent / "portable").mkdir(parents=True)
    e.write_bytes(b"MZ")
    switch.no_update_prompt(e)
    return e


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def write(p, **changes):
    p.parent.mkdir(parents=True, exist_ok=True)
    data = read(p) if p.exists() else {}
    p.write_text(json.dumps({**data, **changes}), encoding="utf-8")


def test_levels_only_touch_that_game(exe):
    general = switch.root(exe) / "Config.json"
    before = general.read_bytes()
    f = sg.config_file(exe, swsh.SHIELD)
    assert sg.apply(exe, swsh.SHIELD, "ryujinx") and not f.exists()       # de fábrica, nada
    for level, scale in (("equilibrado", 2), ("alto", 3), ("maximo", 4)):
        assert sg.apply(exe, swsh.SHIELD, level)
        assert read(f)["res_scale"] == scale
        assert set(read(f)) >= set(read(general))                        # completa: sustituye a la otra
    assert general.read_bytes() == before
    assert sg.apply(exe, "01006A800016E000", "alto")                     # otro juego
    assert not sg.config_file(exe, "01006A800016E000").exists()
    assert sg.apply(exe, swsh.SHIELD, "ryujinx")
    assert not f.exists() and not f.with_name(sg.MARK).exists()
    assert sg.apply(exe, swsh.SHIELD, "no existe") and not f.exists()


def test_follows_general_and_keeps_ingame_changes(exe):
    general = switch.root(exe) / "Config.json"
    f = sg.config_file(exe, swsh.SWORD)
    sg.apply(exe, swsh.SWORD, "alto")
    write(f, audio_volume=0.5, res_scale=1)            # con el juego abierto, Ryujinx guarda aquí
    write(general, system_language="Spanish")
    assert switch.set_room(exe, "Ryujinx-0a1b2c3d", swsh.SWORD)
    sg.apply(exe, swsh.SWORD, "alto")
    d = read(f)
    assert (d["audio_volume"], d["system_language"], d["res_scale"]) == (0.5, "Spanish", 3)
    assert d["multiplayer_mode"] == 1 and d["multiplayer_ldn_passphrase"] == "Ryujinx-0a1b2c3d"
    assert d["use_input_global_config"] is True
    sg.apply(exe, swsh.SWORD, "alto")
    assert read(f)["audio_volume"] == 0.5              # y sigue ahí la próxima vez
    write(general, audio_volume=0.2)                   # lo último que cambias es lo que vale
    sg.apply(exe, swsh.SWORD, "alto")
    assert read(f)["audio_volume"] == 0.2


def test_users_own_game_config(exe):
    f = sg.config_file(exe, swsh.SHIELD)
    mine = {**read(switch.root(exe) / "Config.json"), "res_scale": 2, "anti_aliasing": "Fxaa",
            "audio_volume": 0.3}
    write(f, **mine)
    sg.apply(exe, swsh.SHIELD, "ryujinx")
    assert read(f) == mine
    sg.apply(exe, swsh.SHIELD, "alto")
    sg.apply(exe, swsh.SHIELD, "maximo")
    assert read(f)["res_scale"] == 4 and read(f)["audio_volume"] == 0.3
    assert switch.set_room(exe, "Ryujinx-11111111", swsh.SHIELD)         # antes no llegaba al juego
    assert read(f)["multiplayer_ldn_passphrase"] == "Ryujinx-11111111"
    sg.apply(exe, swsh.SHIELD, "ryujinx")
    assert {k: read(f)[k] for k in sg.KEYS} == {k: mine[k] for k in sg.KEYS}
    assert read(f)["audio_volume"] == 0.3


def test_broken_files(exe):
    general = switch.root(exe) / "Config.json"
    f = sg.config_file(exe, swsh.SHIELD)
    f.parent.mkdir(parents=True)
    f.write_text("{roto", encoding="utf-8")
    assert sg.apply(exe, swsh.SHIELD, "alto") and read(f)["res_scale"] == 3
    assert f.with_name("Config.json.dañado").read_text(encoding="utf-8") == "{roto"
    f.unlink()
    general.write_text("{roto", encoding="utf-8")
    assert not sg.apply(exe, swsh.SHIELD, "alto") and not f.exists()
    assert general.read_text(encoding="utf-8") == "{roto"
