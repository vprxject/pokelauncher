"""La partida de Switch se encuentra sola en Ryujinx, y solo si no hay duda de cuál es."""
import struct

import pytest

from pokedex import pkhex, saves, switch
from pokedex.config import Config
from pokedex.romscan import Game

SHIELD, SWORD = "01008DB008C2C000", "0100ABF008968000"


@pytest.fixture
def pc(tmp_path):
    exe = tmp_path / "Ryujinx" / "Ryujinx.exe"
    (exe.parent / "portable").mkdir(parents=True)
    exe.write_bytes(b"MZ")
    (tmp_path / "bk").mkdir()
    cfg = Config(tmp_path / "c.json")
    cfg.emulator("switch")["path"] = str(exe)
    cfg["backups_dir"] = str(tmp_path / "bk")

    def put(n, title=SHIELD, user=1, kind=1, main=b"A"):
        d = switch.save_dir(exe) / f"{n:016x}"
        for sub in ("0", "1"):
            (d / sub).mkdir(parents=True)
            if main:
                (d / sub / "main").write_bytes(main)
        for name in switch.EXTRA:
            (d / name).write_bytes(struct.pack("<Q16sQB", int(title, 16), bytes([user]) * 16, 0, kind).ljust(512, b"\0"))
        return d
    return cfg, put, tmp_path


def shield(tmp_path, name="Escudo.xci", **kw):
    return Game(id=name, title="Escudo", platform="switch", rom_path=tmp_path / name, gen=8, title_id=SHIELD, **kw)


def test_one_save_is_found(pc):
    cfg, put, tmp = pc
    game = shield(tmp)
    assert saves.save_paths(game, cfg) == []
    put(1, SWORD)
    put(2, kind=2)                                      # noticias del juego
    put(3, kind=5)                                      # caché
    put(4, title="0" * 16)                              # no dice de quién es
    assert saves.save_paths(game, cfg) == []
    mine = put(5)
    (mine.parent / f"{mine.name}.restaurando").mkdir()  # restos de un corte
    assert saves.existing_save_paths(game, cfg) == [mine]
    (mine / "1" / "main").write_bytes(b"a medias, y mas grande")
    assert pkhex.save_file(game, cfg) == mine / "0" / "main"


def test_two_users_are_not_guessed(pc):
    cfg, put, tmp = pc
    a, b = put(1), put(2, user=2)
    game = shield(tmp)
    assert saves.save_paths(game, cfg) == [] and saves.switch_saves(game, cfg) == [a, b]
    assert saves.create_backup(game, cfg) is None
    cfg.game(game.id)["save_dir"] = str(b)
    assert saves.existing_save_paths(game, cfg) == [b]


def test_opened_but_never_saved(pc):
    cfg, put, tmp = pc
    d = put(1, main=b"")
    assert saves.save_paths(shield(tmp), cfg) == [d]
    assert saves.existing_save_paths(shield(tmp), cfg) == [] and saves.create_backup(shield(tmp), cfg) is None


def test_other_emulator_is_left_alone(pc):
    cfg, put, tmp = pc
    put(1)
    other = tmp / "otro.exe"
    other.write_bytes(b"MZ")
    cfg.emulator("switch")["path"] = str(other)
    assert saves.save_paths(shield(tmp), cfg) == []


def test_restore_keeps_the_user_of_this_ryujinx(pc):
    cfg, put, tmp = pc
    game, d = shield(tmp), put(1)
    copy = saves.create_backup(game, cfg)
    for name in switch.EXTRA:                           # el mismo juego en otro PC: otro usuario
        raw = bytearray((d / name).read_bytes())
        raw[8:24] = b"\x07" * 16
        (d / name).write_bytes(raw)
    for sub in ("0", "1"):
        (d / sub / "main").write_bytes(b"B")
    safety = saves.restore_backup(game, cfg, copy)
    assert (d / "0" / "main").read_bytes() == b"A" and (d / "1" / "main").read_bytes() == b"A"
    assert (d / "ExtraData0").read_bytes()[8:24] == b"\x07" * 16
    assert [x.name for x in d.parent.iterdir()] == [d.name]
    saves.restore_backup(game, cfg, safety)             # y se puede volver atrás
    assert (d / "0" / "main").read_bytes() == b"B"


def test_restore_refuses_what_does_not_fit(pc):
    cfg, put, tmp = pc
    game, d = shield(tmp), put(1)
    cfg.game(game.id)["save_dir"] = str(d / "0")        # como se elegía a mano hasta la 1.9.8
    inside = saves.create_backup(game, cfg)
    (d / "0" / "main").write_bytes(b"B")
    del cfg.game(game.id)["save_dir"]
    with pytest.raises(saves.RestoreError, match="otra carpeta"):
        saves.restore_backup(game, cfg, inside)
    whole = saves.create_backup(game, cfg, "pkhex")
    cfg.game(game.id)["save_dir"] = str(d / "0")
    with pytest.raises(saves.RestoreError, match="otra carpeta"):
        saves.restore_backup(game, cfg, whole)
    assert (d / "0" / "main").read_bytes() == b"B" and not (d / "0" / "0").exists()
    saves.restore_backup(game, cfg, inside)
    assert (d / "0" / "main").read_bytes() == b"A"
    del cfg.game(game.id)["save_dir"]
    put(2, user=2)                                      # ahora hay dos: no se elige ninguna
    with pytest.raises(saves.RestoreError, match="No sé cuál"):
        saves.restore_backup(game, cfg, whole)
    assert (d / "0" / "main").read_bytes() == b"A"


def test_random_shares_the_save(pc):
    cfg, put, tmp = pc
    put(1)
    game, rnd = shield(tmp), shield(tmp, "random.pkmod", randomized=True)
    assert saves.same_save(game, rnd, cfg) and saves.shares_save(rnd)
    other = Game(id="gba", title="Rojo", platform="gba", rom_path=tmp / "r.gba", gen=3)
    assert not saves.same_save(game, other, cfg)
