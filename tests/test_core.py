"""Pruebas sin interfaz: detección de juegos y copias de partidas.

Ejecuta:  python -m pytest -q
"""
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokedex.config import Config  # noqa: E402
from pokedex.romscan import match_by_name, scan  # noqa: E402
from pokedex import saves  # noqa: E402


# --- ROMs falsas con cabeceras reales -------------------------------------

def fake_gb(path: Path, title: str):
    data = bytearray(0x8000)
    data[0x134:0x134 + len(title)] = title.encode()
    path.write_bytes(data)


def fake_gba(path: Path, code: str):
    data = bytearray(0x200)
    data[0xAC:0xB0] = code.encode()
    path.write_bytes(data)


def fake_nds(path: Path, code: str):
    data = bytearray(0x200)
    data[0x0C:0x10] = code.encode()
    path.write_bytes(data)


def fake_3ds(path: Path, program_id: int):
    data = bytearray(0x4000 + 0x200)
    data[0x100:0x104] = b"NCSD"
    struct.pack_into("<I", data, 0x120, 0x4000 // 0x200)
    data[0x4000 + 0x100:0x4000 + 0x104] = b"NCCH"
    struct.pack_into("<Q", data, 0x4000 + 0x118, program_id)
    path.write_bytes(data)


def test_header_detection(tmp_path):
    fake_gb(tmp_path / "a.gb", "POKEMON RED")
    fake_gb(tmp_path / "b.gbc", "PM_CRYSTAL")
    fake_gba(tmp_path / "c.gba", "BPES")
    fake_nds(tmp_path / "d.nds", "IREO")
    fake_3ds(tmp_path / "e.3ds", 0x0004000000055E00)
    games = {g.entry.key: g for g in scan(tmp_path)}
    assert set(games) == {"red", "crystal", "emerald", "black2", "y"}
    assert games["y"].title_id == "0004000000055E00"
    assert all(g.detected_by in ("cabecera", "title id") for g in games.values())
    # ordenados por generación
    assert [g.gen for g in scan(tmp_path)] == [1, 2, 3, 5, 6]


def test_name_detection():
    cases = {
        ("Pokemon - Edicion Rojo Fuego (Spain)", "gba"): "firered",
        ("Pokemon Rojo (S)", "gb"): "red",
        ("Pokémon Edición Negra 2 [España]", "nds"): "black2",
        ("Pokemon - Black Version 2 (USA)", "nds"): "black2",
        ("Pokemon Ultra Sun", "3ds"): "ultrasun",
        ("Pokemon Sol", "3ds"): "sun",
        ("Pokemon Rubi Omega", "3ds"): "omegaruby",
        ("Pokemon Y", "3ds"): "y",
        ("Pokemon Diamante Brillante", "switch"): "brilliantdiamond",
        ("Pokemon Purpura", "switch"): "violet",
        ("Pokemon Let's Go Eevee", "switch"): "letsgoeevee",
        ("Pokemon HeartGold", "nds"): "heartgold",
    }
    for (name, platform), key in cases.items():
        entry = match_by_name(name, platform)
        assert entry and entry.key == key, (name, entry)
    assert match_by_name("Mi Hack Raro", "gba") is None


def test_switch_extras_skipped(tmp_path):
    (tmp_path / "Pokemon Escarlata [0100A3D008C5C000].nsp").write_bytes(b"x")
    (tmp_path / "Pokemon Escarlata [0100A3D008C5C800][v3].nsp").write_bytes(b"x")
    (tmp_path / "Pokemon Escudo DLC.nsp").write_bytes(b"x")
    games = scan(tmp_path)
    assert len(games) == 1 and games[0].entry.key == "scarlet"
    assert games[0].detected_by == "title id"


def test_unknown_rom_listed(tmp_path):
    fake_gba(tmp_path / "Pokemon Radical Red.gba", "BPRE")  # hack sobre Rojo Fuego
    fake_gba(tmp_path / "Hack Sin Nombre.gba", "ZZZZ")
    games = scan(tmp_path)
    assert {g.detected_by for g in games} == {"cabecera", "desconocido"}


def test_backup_and_restore(tmp_path):
    roms = tmp_path / "roms"
    roms.mkdir()
    fake_gba(roms / "Esmeralda.gba", "BPES")
    sav = roms / "Esmeralda.sav"
    sav.write_bytes(b"partida-1")
    cfg = Config(tmp_path / "config.json")
    cfg["backups_dir"] = str(tmp_path / "backups")
    cfg["max_backups"] = 3
    game = scan(roms)[0]

    first = saves.create_backup(game, cfg, "antes")
    assert first and first.exists()
    assert saves.create_backup(game, cfg, "despues") is None  # sin cambios -> no duplica

    sav.write_bytes(b"partida-2")
    assert saves.create_backup(game, cfg, "despues")
    assert len(saves.list_backups(game, cfg)) == 2

    saves.restore_backup(game, cfg, first)
    assert sav.read_bytes() == b"partida-1"
    # se guardó una copia "pre-restaurar" con partida-2
    assert saves.list_backups(game, cfg)[0].reason == "pre-restaurar"

    for i in range(5):
        sav.write_bytes(f"p{i}".encode())
        saves.create_backup(game, cfg)
    assert len(saves.list_backups(game, cfg)) == 3


def test_3ds_save_dir_restore(tmp_path):
    roms = tmp_path / "roms"
    roms.mkdir()
    fake_3ds(roms / "Pokemon X.3ds", 0x0004000000055D00)
    cfg = Config(tmp_path / "config.json")
    cfg["backups_dir"] = str(tmp_path / "backups")
    cfg["azahar_user_dir"] = str(tmp_path / "Azahar")
    game = scan(roms)[0]
    [save_dir] = saves.save_paths(game, cfg)
    assert save_dir.as_posix().endswith("title/00040000/00055d00/data")
    (save_dir / "00000001").mkdir(parents=True)
    (save_dir / "00000001" / "main").write_bytes(b"A")
    b = saves.create_backup(game, cfg)
    (save_dir / "00000001" / "main").write_bytes(b"B")
    (save_dir / "basura").write_bytes(b"?")
    saves.restore_backup(game, cfg, b)
    assert (save_dir / "00000001" / "main").read_bytes() == b"A"
    assert not (save_dir / "basura").exists()


def _gba_save(tmp_path, keep=20):
    roms = tmp_path / "roms"
    roms.mkdir()
    fake_gba(roms / "Esmeralda.gba", "BPES")
    cfg = Config(tmp_path / "config.json")
    cfg["backups_dir"] = str(tmp_path / "backups")
    cfg["max_backups"] = keep
    return roms, cfg, scan(roms)[0], roms / "Esmeralda.sav"


@pytest.mark.parametrize("keep", [1, 3])
def test_restore_oldest_with_full_quota(tmp_path, keep):
    _roms, cfg, game, sav = _gba_save(tmp_path, keep)
    for i in range(keep):
        sav.write_bytes(b"v%d" % i)
        saves.create_backup(game, cfg)
    sav.write_bytes(b"actual")
    oldest = saves.list_backups(game, cfg)[-1].path
    safety = saves.restore_backup(game, cfg, oldest)
    assert sav.read_bytes() == b"v0"
    assert oldest.exists() and safety.exists()


def test_restore_after_moving_or_renaming(tmp_path):
    roms, cfg, game, sav = _gba_save(tmp_path)
    sav.write_bytes(b"buena")
    (roms / "Esmeralda.ss1").write_bytes(b"estado")
    b = saves.create_backup(game, cfg)
    moved = tmp_path / "otra"
    roms.rename(moved)
    (moved / "Esmeralda.gba").rename(moved / "Mi Esmeralda.gba")
    (moved / "Esmeralda.sav").unlink()
    (moved / "Esmeralda.ss1").unlink()
    (moved / "Mi Esmeralda.sav").write_bytes(b"mala")
    game.rom_path = moved / "Mi Esmeralda.gba"
    saves.restore_backup(game, cfg, b)
    assert (moved / "Mi Esmeralda.sav").read_bytes() == b"buena"
    assert (moved / "Mi Esmeralda.ss1").read_bytes() == b"estado"
    assert not roms.exists()
    # Y con una carpeta de partida elegida a mano, va a esa
    own = tmp_path / "propia"
    own.mkdir()
    cfg.game(game.id)["save_dir"] = str(own)
    saves.restore_backup(game, cfg, b)
    assert (own / "Esmeralda.sav").read_bytes() == b"buena"


def _3ds_save(tmp_path):
    roms = tmp_path / "roms"
    roms.mkdir()
    fake_3ds(roms / "Pokemon X.3ds", 0x0004000000055D00)
    cfg = Config(tmp_path / "config.json")
    cfg["backups_dir"] = str(tmp_path / "backups")
    cfg["azahar_user_dir"] = str(tmp_path / "Azahar")
    game = scan(roms)[0]
    [folder] = saves.save_paths(game, cfg)
    folder.mkdir(parents=True)
    (folder / "main").write_bytes(bytes(range(256)) * 200)
    return cfg, game, folder


def test_restore_damaged_copy_keeps_save(tmp_path):
    cfg, game, folder = _3ds_save(tmp_path)
    b = saves.create_backup(game, cfg)
    raw = bytearray(b.read_bytes())
    at = raw.find(b"files/0/main") + 20
    raw[at] ^= 0xFF
    raw[at + 5] ^= 0xFF
    b.write_bytes(raw)
    (folder / "main").write_bytes(b"actual")
    with pytest.raises(saves.RestoreError, match="dañada"):
        saves.restore_backup(game, cfg, b)
    b.write_bytes(b"esto no es un zip")
    with pytest.raises(saves.RestoreError, match="dañada"):
        saves.restore_backup(game, cfg, b)
    assert (folder / "main").read_bytes() == b"actual"
    assert [p.name for p in folder.parent.iterdir()] == ["data"]


def test_restore_write_error_rolls_back(tmp_path, monkeypatch):
    cfg, game, folder = _3ds_save(tmp_path)
    b = saves.create_backup(game, cfg)
    (folder / "main").write_bytes(b"actual")
    rename = Path.rename

    def locked(self, target):
        if self.name.endswith(".restaurando"):
            raise PermissionError("en uso")
        return rename(self, target)
    monkeypatch.setattr(Path, "rename", locked)
    with pytest.raises(PermissionError):
        saves.restore_backup(game, cfg, b)
    assert (folder / "main").read_bytes() == b"actual"
    assert [p.name for p in folder.parent.iterdir()] == ["data"]


def test_restore_without_known_folder(tmp_path):
    """Switch sin carpeta elegida y con la original borrada: avisa en vez de decir «Listo»."""
    cfg, game, folder = _3ds_save(tmp_path)
    b = saves.create_backup(game, cfg)
    import shutil
    shutil.rmtree(folder)
    game.platform = "switch"
    with pytest.raises(saves.RestoreError, match="elige su carpeta"):
        saves.restore_backup(game, cfg, b)


def fake_ncch(path: Path, program_id: int):
    data = bytearray(0x200)
    data[0x100:0x104] = b"NCCH"
    struct.pack_into("<Q", data, 0x118, program_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_azahar_installed(tmp_path):
    user = tmp_path / "Azahar"
    title = user / "sdmc" / "Nintendo 3DS" / ("0" * 32) / ("0" * 32) / "title"
    fake_ncch(title / "00040000" / "0011c500" / "content" / "00000000.app", 0x000400000011C500)
    (title / "00040000" / "0011c500" / "content" / "00000001.app").write_bytes(b"manual")
    # actualización: otra carpeta, se ignora
    fake_ncch(title / "0004000e" / "0011c500" / "content" / "00000000.app", 0x0004000E0011C500)
    # X instalado y además como archivo: no se duplica
    fake_ncch(title / "00040000" / "00055d00" / "content" / "00000000.app", 0x0004000000055D00)
    roms = tmp_path / "roms"
    roms.mkdir()
    fake_3ds(roms / "romX.cxi", 0x0004000000055D00)  # .cxi = NCCH suelto
    games = scan(roms, user)
    keys = sorted(g.entry.key for g in games)
    assert keys == ["alphasapphire", "x"]
    alpha = next(g for g in games if g.entry.key == "alphasapphire")
    assert alpha.rom_path.name == "00000000.app" and alpha.detected_by == "instalado en Azahar"
    x = next(g for g in games if g.entry.key == "x")
    assert x.rom_path.name == "romX.cxi"
    # la copia de seguridad solo incluye data/, nunca el juego instalado
    cfg = Config(tmp_path / "config.json")
    cfg["azahar_user_dir"] = str(user)
    [p] = saves.save_paths(alpha, cfg)
    assert p.name == "data"


def test_graphics_apply(tmp_path):
    from pokedex import graphics
    mgba = tmp_path / "mGBA"
    (mgba / "shaders" / "agb001.shader").mkdir(parents=True)
    (mgba / "shaders" / "agb001.shader" / "manifest.ini").write_text(
        "[shader]\nname=AGB-001\ndescription=GBA\n")
    (mgba / "config.ini").write_text("[gba.input.QT_K]\nkeyA=88\n\n[ports.qt]\nfullscreen=0\nwidth=480\n")
    mel = tmp_path / "melonDS"
    mel.mkdir()
    (mel / "melonDS.toml").write_text("[3D]\nRenderer = 0\n\n[3D.Soft]\nThreaded = true\n\n"
                                      "[Screen]\nUseGL = false\n\n[JIT]\nEnable = false\n")
    aza = tmp_path / "Azahar" / "user" / "config"
    aza.mkdir(parents=True)
    (aza / "qt-config.ini").write_text("[Renderer]\nresolution_factor\\default=true\n"
                                       "resolution_factor=1\ntexture_filter\\default=true\n"
                                       "texture_filter=0\n\n[Layout]\nfilter_mode=true\n")
    cfg = Config(tmp_path / "config.json")
    cfg.emulator("gameboy")["path"] = str(mgba / "mGBA.exe")
    cfg.emulator("nds")["path"] = str(mel / "melonDS.exe")
    cfg["azahar_user_dir"] = str(tmp_path / "Azahar" / "user")
    assert graphics.settings(cfg)["gba_shader"] == ""      # de serie, sin filtro
    cfg["graphics"] = {"gba_shader": "agb001", "ds_scale": 3, "3ds_scale": 3, "3ds_texture_filter": 4}
    cfg.save()
    assert graphics.settings(Config(cfg.path))["gba_shader"] == "agb001"      # el guardado se respeta

    assert [s[0] for s in graphics.list_mgba_shaders(cfg)] == ["agb001"]
    for key in ("gameboy", "nds", "3ds"):
        assert graphics.apply_for(key, cfg)
        assert not graphics.apply_for(key, cfg)  # segunda vez: nada que cambiar

    ini = (mgba / "config.ini").read_text()
    assert "keyA=88" in ini and "width=480" in ini
    assert f"shader={mgba / 'shaders' / 'agb001.shader'}" in ini
    toml = (mel / "melonDS.toml").read_text()
    assert "[3D]\nRenderer = 1" in toml and "[Screen]\nUseGL = true" in toml
    assert "[3D.GL]\nScaleFactor = 3" in toml and "[JIT]\nEnable = false" in toml
    q = (aza / "qt-config.ini").read_text()
    assert "resolution_factor\\default=false\nresolution_factor=3" in q
    assert "texture_filter=4" in q and "[Layout]\nfilter_mode=true" in q

    cfg["graphics"] = {"gba_shader": "", "ds_scale": 1, "3ds_scale": 1, "3ds_texture_filter": 0}
    for key in ("gameboy", "nds", "3ds"):
        graphics.apply_for(key, cfg)
    assert "shader=\n" in (mgba / "config.ini").read_text()
    assert "Renderer = 0" in (mel / "melonDS.toml").read_text()


def test_randomizer_pairs_and_library(tmp_path):
    from pokedex import randomizer as rnd
    from pokedex.romscan import scan_randomized
    values = rnd.default_values()
    values.update(rnd.PRESETS["Nuzlocke"])
    pairs = rnd.to_pairs(values)
    assert "StartersMod=RANDOM_WITH_TWO_EVOLUTIONS" in pairs
    assert "TrainersLevelModified=true" in pairs and "TrainersLevelModifier=10" in pairs
    assert "WildLevelsModified=false" in pairs
    tweaks = int(next(p for p in pairs if p.startswith("CurrentMiscTweaks=")).split("=")[1])
    assert tweaks & (1 << 3) and tweaks & (1 << 12)          # texto rápido + sin Huevo Suerte
    assert not any(p.startswith("FASTEST_TEXT") for p in pairs)

    cfg = Config(tmp_path / "config.json")
    cfg["random_dir"] = str(tmp_path / "random")
    roms = tmp_path / "roms"
    roms.mkdir()
    fake_gba(roms / "Rojo Fuego.gba", "BPRS")
    game = scan(roms)[0]
    out = rnd.output_path(cfg, game, 777)
    assert out.name == "Rojo Fuego - Random 777.gba"
    out.write_bytes((roms / "Rojo Fuego.gba").read_bytes())
    rnd.write_sidecar(out, game, 777, "Nuzlocke", values, "429ABC")
    [rg] = scan_randomized(cfg["random_dir"])
    assert rg.randomized and rg.rando["seed"] == 777 and rg.title == game.title
    assert rg.id.startswith("rnd-") and rg.id != game.id
    # la carpeta de randomizadas no se cuela en la biblioteca aunque esté dentro de roms
    cfg2_random = roms / "randomizadas"
    cfg2_random.mkdir()
    (cfg2_random / "x.gba").write_bytes(out.read_bytes())
    assert len(scan(roms, random_dir=cfg2_random)) == 1


def test_online_invites_and_prefill(tmp_path):
    from pokedex import online
    inv = online.Invite("26.12.34.56", 24872, "abc123", "Pokémon X")
    back = online.parse_invite("hola, únete: " + inv.code())
    assert (back.ip, back.port, back.password, back.game) == ("26.12.34.56", 24872, "abc123", "Pokémon X")
    # también vale el texto completo o datos sueltos
    assert online.parse_invite(inv.text()).password == "abc123"
    loose = online.parse_invite("IP: 26.1.2.3 Puerto: 5000 Contraseña: zz")
    assert (loose.ip, loose.port, loose.password) == ("26.1.2.3", 5000, "zz")
    assert online.parse_invite("nada por aquí") is None
    assert online.radmin_ip([("Ethernet", "192.168.1.5"), ("Radmin VPN", "26.7.8.9")]) == "26.7.8.9"
    assert online.radmin_ip([("Wi-Fi", "192.168.1.5")]) is None

    cfg = Config(tmp_path / "config.json")
    cfg["azahar_user_dir"] = str(tmp_path / "Azahar")
    ini = tmp_path / "Azahar" / "config" / "qt-config.ini"
    ini.parent.mkdir(parents=True)
    ini.write_text("[UI]\nMultiplayer\\ip\\default=true\nMultiplayer\\ip=\n"
                   "Multiplayer\\port\\default=true\nMultiplayer\\port=24872\n\n[Core]\nx=1\n")
    assert online.prefill_direct_connect(cfg, "26.7.8.9", 5000)
    text = ini.read_text()
    assert "Multiplayer\\ip\\default=false\nMultiplayer\\ip=26.7.8.9" in text
    assert "Multiplayer\\port=5000" in text and "[Core]\nx=1" in text
    args = online.room_args("Sala", 5000, "pw", "Pokémon X", "0004000000055D00", 4,
                            tmp_path / "l.log", tmp_path / "b.txt")
    assert args[args.index("--preferred-app-id") + 1] == "0004000000055D00"
    assert "--password" in args and "--preferred-game" not in args


# --- procesos (v1.1) ---------------------------------------------------------------------
def test_procs_find_by_folder_and_exe(tmp_path):
    from pokedex import procs
    emus = tmp_path / "emuladores"
    radmin = tmp_path / "Radmin VPN" / "RvRvpnGui.exe"
    fake = [
        (10, "azahar-room.exe", str(emus / "Azahar" / "azahar-room.exe")),
        (11, "java.exe", str(emus / "UPR-FVX" / "java" / "bin" / "java.exe")),
        (12, "RvRvpnGui.exe", str(radmin)),
        (13, "chrome.exe", str(tmp_path / "Chrome" / "chrome.exe")),
        (14, "System", None),
        # misma raíz de nombre pero otra carpeta: no debe contar
        (15, "x.exe", str(tmp_path / "emuladores-viejos" / "x.exe")),
    ]
    assert {p for p, _ in procs.find(under=emus, processes=fake)} == {10, 11}
    assert [p for p, _ in procs.find(exe=radmin, processes=fake)] == [12]
    both = procs.find_any([emus, emus / "Azahar"], processes=fake)
    assert sorted(p for p, _ in both) == [10, 11]


def test_procs_noop_outside_windows():
    from pokedex import procs
    if not procs.IS_WINDOWS:
        assert procs.adopt(1234) is False
        assert procs.kill_pids([1234]) == 0
        assert procs.list_processes() == []


def test_azahar_confirm_close_disabled(tmp_path):
    from pokedex import graphics
    from pokedex.config import Config
    cfg = Config(tmp_path / "c.json")
    cfg["azahar_user_dir"] = str(tmp_path / "user")
    graphics.apply_azahar(cfg)
    ini = (tmp_path / "user" / "config" / "qt-config.ini").read_text()
    assert "confirmClose=false" in ini and "check_for_update_on_start=false" in ini


# --- ruleta -----------------------------------------------------------------------------------
def test_ruleta_slots_and_pick(tmp_path):
    import random
    from collections import Counter
    from pokedex import ruleta
    opts = ruleta.default_options("ganador")
    slots = ruleta.build_slots(opts)
    active = {i for i, o in enumerate(opts) if o.weight > 0}
    assert set(slots) == active                     # todas las activas tienen casilla
    assert all(opts[i].weight > 0 for i in slots)   # las de 0 % no salen
    assert not any(slots[k] == slots[(k + 1) % len(slots)] for k in range(len(slots)))
    c = Counter(slots)
    nada = next(i for i, o in enumerate(opts) if o.id == "nada")
    legend = next(i for i, o in enumerate(opts) if o.id == "legendario")
    assert c[nada] > c[legend] == 1                 # más % → más casillas
    rng = random.Random(7)
    picks = Counter(ruleta.pick(opts, rng) for _ in range(50000))
    probs = ruleta.probabilities(opts)
    assert all(abs(picks[i] / 50000 - probs[i]) < 0.01 for i in range(len(opts)))
    assert picks[next(i for i, o in enumerate(opts) if o.id == "caramelo")] == 0


def test_ruleta_save_load_reset_history(tmp_path):
    from pokedex import ruleta
    from pokedex.config import Config
    cfg = Config(tmp_path / "c.json")
    opts = ruleta.load(cfg, "perdedor")
    opts.append(ruleta.new_custom("Mi castigo", 3))
    opts[0].weight = 50
    ruleta.save(cfg, "perdedor", opts)
    again = ruleta.load(Config(tmp_path / "c.json"), "perdedor")
    assert again[-1].name == "Mi castigo" and again[-1].custom and again[-1].pokemon == ruleta.DITTO
    assert again[0].weight == 50
    assert ruleta.reset(cfg, "perdedor")[0].weight != 50
    for _ in range(ruleta.MAX_HISTORY + 5):
        ruleta.add_history(cfg, "ganador", again[0])
    assert len(ruleta.history(cfg)) == ruleta.MAX_HISTORY


# --- PKHeX / ruleta en la partida ------------------------------------------------------------
def test_pkhex_actions_and_availability():
    from pokedex import pkhex, ruleta
    opts = {o.id: o for o in ruleta.default_options("ganador") + ruleta.default_options("perdedor")}
    assert pkhex.action_for(opts["competitivo"]) == "item:competitivo"
    assert pkhex.action_for(opts["nada"]) == ""
    assert pkhex.action_for(opts["p_curas"]) == ""
    assert pkhex.action_for(ruleta.new_custom()) == ""
    mon = {"slot": 0, "species": 4, "level": 10, "shiny": False, "held_item": 0,
           "abilities": [{"id": 66, "name": "Mar Llamas"}, {"id": 66, "name": "Mar Llamas"},
                         {"id": 94, "name": "Poder Solar"}], "ability_index": 0}
    info = {"generation": 4, "money": 100, "box_free": 3, "party": [mon], "boxed": [],
            "features": {"eggs": True, "abilities": True, "hidden_ability": False, "natures": True,
                         "evs": True, "held_items": True, "shiny_charm": 0, "rare_candy": 50},
            "catalog": {"species": [{"id": 1, "n": "Bulbasaur"}], "competitivo": [{"id": 234, "n": "Restos"}],
                        "menta": []}}
    assert pkhex.availability("item:competitivo", info)[0]
    assert not pkhex.availability("item:evolutivo", info)[0]
    assert not pkhex.availability("fixed:shiny_charm", info)[0]
    assert pkhex.availability("fixed:rare_candy", info)[0]
    assert not pkhex.availability("legendario", info)[0]
    assert pkhex.availability("huevo", info)[0]
    assert not pkhex.availability("parche", info)[0]          # Gen 4: sin ocultas
    assert not pkhex.availability("capsula", info)[0]         # una sola habilidad
    assert pkhex.availability("menta", info)[0]               # sin mentas: naturaleza directa
    assert not pkhex.availability("p_objeto", info)[0]        # nadie lleva objeto
    assert not pkhex.availability("p_pc", info)[0]            # un solo Pokémon
    assert pkhex.availability("p_dinero", info)[0]
    mon["shiny"] = True
    assert not pkhex.availability("menta", info)[0]           # Gen 4: perdería el brillo
    info["generation"] = 5
    info["features"]["hidden_ability"] = True
    assert pkhex.ability_target(mon, True, 5) == "Poder Solar"


def test_pkhex_save_file(tmp_path):
    from pokedex import pkhex
    from pokedex.config import Config
    from pokedex.romscan import Game
    rom = tmp_path / "Pokemon Platino.nds"
    rom.write_bytes(b"x")
    (tmp_path / "Pokemon Platino.ml1").write_bytes(b"state")
    sav = tmp_path / "Pokemon Platino.sav"
    sav.write_bytes(b"s" * 10)
    cfg = Config(tmp_path / "c.json")
    g = Game(id="pt", title="Platino", platform="nds", rom_path=rom, gen=4)
    assert pkhex.save_file(g, cfg) == sav
    folder = tmp_path / "switch"
    (folder / "0").mkdir(parents=True)
    (folder / "0" / "main").write_bytes(b"m" * 20)
    cfg.game("sw")["save_dir"] = str(folder)
    g2 = Game(id="sw", title="Espada", platform="switch", rom_path=tmp_path / "x.nsp", gen=8)
    assert pkhex.save_file(g2, cfg) == folder / "0" / "main"


def test_history_mark_applied(tmp_path):
    from pokedex import ruleta
    from pokedex.config import Config
    cfg = Config(tmp_path / "c.json")
    o = ruleta.default_options("ganador")[0]
    eid = ruleta.add_history(cfg, "ganador", o)
    ruleta.mark_applied(cfg, eid, "Hecho", "Platino")
    h = ruleta.history(cfg)[0]
    assert h["applied"] == "Hecho" and h["game"] == "Platino"


def test_config_paths_survive_moving_the_folder(tmp_path):
    import json
    from pokedex import config as C
    (C.APP_DIR / "data").mkdir(exist_ok=True)         # en una copia recién bajada aún no está
    old = r"C:\Users\X\Desktop\viejo\pokedex-launcher"
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"random_dir": old + r"\data\randomizadas",
                             "backups_dir": str(C.APP_DIR / "emuladores" / "UPR-FVX")}))
    c = C.Config(p)
    assert c.data["random_dir"] == str(C.APP_DIR / "data" / "randomizadas")
    assert c.data["backups_dir"] == C.DEFAULTS["backups_dir"]      # nunca dentro de emuladores
    c.save()
    saved = json.loads(p.read_text())
    assert saved["random_dir"].startswith(C.APP_TOKEN)
    assert C.Config(p).data["random_dir"] == c.data["random_dir"]


def test_diagnostics_report_is_anonymous(tmp_path, monkeypatch):
    import os
    from pokedex import diagnostics as diag
    home = os.path.expanduser("~")
    checks = [diag.Check("Online", "Radmin VPN", diag.OK, "IP 26.10.20.30"),
              diag.Check("Juegos", "Carpeta de ROMs", diag.ERROR, f"No existe: {home}/ROMs", "Elígela"),
              diag.Check("PKHeX", "PokeBridge", diag.OK, "PKHeX.Core 26.12.2")]
    text = diag.report(checks, log_lines=0)
    assert "26.10.20.30" not in text and "26.x.x.x" in text
    assert home not in text and "%USERPROFILE%" in text
    assert "26.12.2" in text and "→ Elígela" in text
    assert "1 errores" in text


def test_diagnostics_run_does_not_crash(tmp_path):
    from pokedex import diagnostics as diag
    from pokedex.config import Config
    cfg = Config(tmp_path / "c.json")
    cfg.data["roms_dir"] = str(tmp_path)
    checks = diag.run(cfg, [])
    groups = {c.group for c in checks}
    assert {"Sistema", "Juegos", "Emuladores", "Randomizer", "PKHeX"} <= groups
    assert not any(c.group == "Diagnóstico" for c in checks)     # ninguna comprobación rota


def test_diagnostics_direct_and_switch_rando(tmp_path, monkeypatch):
    import types
    from pokedex import diagnostics as diag
    from pokedex import bridge, switch, swsh, upnp
    from pokedex.config import Config
    cfg = Config(tmp_path / "c.json")

    def no(_ips, timeout=3):
        raise upnp.UpnpError("cgnat")
    monkeypatch.setattr(upnp, "look", no)
    monkeypatch.setattr(bridge, "EXE", tmp_path / "pokepuente.exe")
    assert diag.check_direct(cfg).status == diag.WARN            # lo ha quitado el antivirus
    bridge.EXE.write_bytes(b"")
    assert diag.check_direct(cfg).status == diag.OK              # automática: el router da igual
    cfg.data["online_modo"] = "router"
    c = diag.check_direct(cfg)
    assert c.status == diag.INFO and "IP pública" in c.detail
    monkeypatch.setattr(upnp, "look", lambda ips, timeout=3: None)
    assert diag.check_direct(cfg).status == diag.OK

    monkeypatch.setattr(switch, "DATA_DIR", tmp_path)
    monkeypatch.setattr(switch, "has_update", lambda exe, tid: True)
    game = types.SimpleNamespace(platform="switch", title_id=swsh.SHIELD, randomized=False)
    one = lambda: diag.check_switch_rando(cfg, tmp_path / "Ryujinx.exe", [game, game])  # noqa: E731
    assert [x.status for x in one()] == [diag.INFO]              # sin preparar todavía
    folder = switch.data_dir(swsh.SHIELD)
    folder.mkdir(parents=True)
    (folder / "algo").write_bytes(b"1")
    assert one()[0].status == diag.WARN                          # a medias
    monkeypatch.setattr(swsh, "check", lambda f: None)
    assert one()[0].status == diag.OK
    left = switch.extract_dir(swsh.SHIELD)
    left.mkdir(parents=True)
    (left / "x").write_bytes(b"1")
    assert [x.status for x in one()] == [diag.OK, diag.WARN]     # quedan los GB de la extracción
    monkeypatch.setattr(switch, "has_update", lambda exe, tid: False)
    assert "1.3.2" in one()[0].detail


# --- giro y sonido de la ruleta ---------------------------------------------------------------
def test_ruleta_motion_matches_its_clock():
    from pokedex import ruleta
    ts = [i / 500 for i in range(501)]
    ps = [ruleta.spin_progress(t) for t in ts]
    assert ps[0] == 0 and ps[-1] == 1 and all(a < b for a, b in zip(ps, ps[1:]))
    assert all(abs(ruleta.spin_time(p) - t) < 1e-6 for p, t in zip(ps, ts))
    start, end, n = 37.0, 37 + 1500.0, 36
    cross = ruleta.crossings(start, end, n)
    # contado a mano: un cruce cada vez que cambia la casilla que hay arriba
    slot = [int((start + (end - start) * ruleta.spin_progress(i / 20000)) / 10 + 0.5)
            for i in range(20001)]
    seen = [i / 20000 for i in range(1, 20001) if slot[i] != slot[i - 1]]
    assert len(seen) == len(cross) and all(abs(a - b) < 1e-3 for a, b in zip(seen, cross))
    assert cross[-1] - cross[-2] > 5 * (cross[20] - cross[19])       # frena de verdad


def test_ruleta_sound_tracks_mix_without_clipping():
    import io
    import wave
    from pokedex import ruleta, ruleta_sonido as rs
    tracks = []
    for wheel, secs, good in (("ganador", 2.0, True), ("perdedor", 2.5, False)):
        cross = [t * secs for t in ruleta.crossings(0, 700, 36)]
        t = rs.render(cross, secs, 10, wheel, good)
        assert len(t) == int((secs + 2.2) * rs.RATE)
        assert 0.4 < max(map(abs, t)) <= rs.LEVEL + 1e-6
        tracks.append(t)
    with wave.open(io.BytesIO(rs.mix([(tracks[0], 1.0), (tracks[1], 0.0)]))) as w:
        assert w.getframerate() == rs.RATE and w.getnframes() == len(tracks[1])
    player, out = rs.Player(), []
    player.add("ganador", tracks[0], 1.0)
    player.add("perdedor", tracks[1], 99.0)          # ya acabada: no se mezcla
    player.play(out.append)
    assert list(player.tracks) == ["ganador"] and out[0][:4] == b"RIFF"
    player.tracks.clear()
    player.play(out.append)
    assert out[1] is None


def test_scan_ignores_other_files_without_opening_them(tmp_path, monkeypatch):
    """Un RomFS extraído junto a los juegos (miles de archivos) no puede frenar el arranque."""
    from pathlib import Path

    from pokedex import romscan
    romfs = tmp_path / "romfs" / "bin"
    romfs.mkdir(parents=True)
    for i in range(50):
        (romfs / f"{i}.gfpak").write_bytes(b"x")
    (tmp_path / "Pokemon Rojo.GB").write_bytes(b"\0" * 0x200)
    (tmp_path / "carpeta.nds").mkdir()
    random_dir = tmp_path / "randomizadas"
    random_dir.mkdir()
    (random_dir / "Pokemon Azul.gb").write_bytes(b"\0" * 0x200)
    looked = []
    for name in ("is_file", "resolve"):
        real = getattr(Path, name)
        monkeypatch.setattr(Path, name, lambda self, *a, _r=real, **k: (looked.append(self), _r(self, *a, **k))[1])
    games = romscan.scan(tmp_path, None, random_dir)
    assert [g.rom_path.name for g in games] == ["Pokemon Rojo.GB"]
    assert not [p for p in looked if p.suffix == ".gfpak"]


# --- randomizador: opciones por juego --------------------------------------------------
def _cartridge(tmp_path, key, lang="S"):
    from pokedex.catalog import BY_KEY
    from pokedex.romscan import Game
    e = BY_KEY[key]
    head = bytearray(0x200)
    for pos in (0x142, 0xAF, 0x0F):
        head[pos] = ord(lang)
    rom = tmp_path / f"{key}-{lang}"
    rom.write_bytes(head)
    return Game(id=key, title=e.title, platform=e.platform, rom_path=rom, gen=e.gen, entry=e,
                title_id=e.title_ids[0] if e.title_ids else None)


def test_rando_options_by_game(tmp_path):
    from pokedex import randomizer as rnd

    def shown(key, opt, lang="S"):
        return rnd.exists_in(rnd.ALL_OPTS[opt], _cartridge(tmp_path, key, lang))

    def value(key, opt, v):
        return rnd.choice_ok(rnd.ALL_OPTS[opt], v, _cartridge(tmp_path, key))
    assert not shown("crystal", "BattleStyleMode") and shown("emerald", "BattleStyleMode")
    assert shown("white2", "FORCE_CHALLENGE_MODE") and not shown("white", "FORCE_CHALLENGE_MODE")
    assert shown("ultrasun", "SOS_BATTLES_FOR_ALL") and not shown("x", "SOS_BATTLES_FOR_ALL")
    assert shown("x", "SwapTrainerMegaEvos") and not shown("platinum", "SwapTrainerMegaEvos")
    assert shown("sun", "TotemPokemonMod") and not shown("shield", "TotemPokemonMod")
    assert not shown("yellow", "Starter3") and shown("blue", "Starter3")
    assert value("white2", "BattleStyleMode", "TRIPLE_BATTLE")
    assert not value("sun", "BattleStyleMode", "TRIPLE_BATTLE")
    assert not value("shield", "BattleStyleMode", "ROTATION_BATTLE")
    assert not value("x", "UpdateMovesGen", "6") and value("x", "UpdateMovesGen", "7")
    # Los presets de siempre se pueden usar en cualquier juego
    for key in rnd.CAPS:
        g = _cartridge(tmp_path, key)
        for name in rnd.PRESETS:
            assert not rnd.problem({**rnd.default_values(), **rnd.PRESETS[name]}, g)


def test_rando_new_options(tmp_path):
    from pokedex import randomizer as rnd
    white2, x = _cartridge(tmp_path, "white2"), _cartridge(tmp_path, "x")
    v = {**rnd.default_values(), "StartersMod": "CUSTOM", "Starter1": 25, "Starter3": 7,
         "BattleStyleMode": "DOUBLE_BATTLE", "BattleStyleScope": "BOSS", "LimitGens": [1, 7],
         "AdditionalBossTrainerPokemon": 2, "UpdateMovesGen": "8"}
    assert rnd.problem(v, white2) == ""
    pairs = rnd.to_pairs(rnd.usable_values(v, white2))
    for p in ("CustomStarters=25,0,7", "BossBattleStyle=DOUBLE_BATTLE", "LimitGens=1",
              "AdditionalBossTrainerPokemon=2", "AdditionalImportantTrainerPokemon=2",
              "UpdateMoves=true", "UpdateMovesToGeneration=8"):
        assert p in pairs
    assert not any(p.startswith("AdditionalRegular") for p in pairs)
    everyone = rnd.to_pairs({**v, "TrainerBuffScope": "ALL", "BattleStyleScope": "ALL"})
    assert "AdditionalRegularTrainerPokemon=2" in everyone and "BattleStyle=DOUBLE_BATTLE" in everyone
    # Lo que no puede salir bien se dice antes de empezar
    assert "posteriores" in rnd.problem({**v, "LimitGens": [7]}, x)
    assert "dos veces" in rnd.problem({**v, "Starter3": 25}, x)
    assert "al menos un inicial" in rnd.problem({**v, "Starter1": 0, "Starter3": 0}, x)
    assert "Cualquiera" in rnd.problem({**v, "StartersTypeMod": "TRIANGLE"}, x)
    # Un preset guardado con una versión anterior no tiene las claves nuevas
    assert not any(p.startswith(("CustomStarters", "LimitGens", "BattleStyle", "BossBattle", "UpdateMoves"))
                   for p in rnd.to_pairs({"StartersMod": "COMPLETELY_RANDOM"}))


def test_rando_relax(tmp_path):
    """Si las opciones no dejan ningún inicial, se quitan de una en una hasta que haya."""
    from pokedex import randomizer as rnd
    g = _cartridge(tmp_path, "firered")
    out = ("ERROR: Could not save ROM: com.uprfvx.random.exceptions.RandomizationException: "
           "No valid starters of type FIREfound!\n"
           "\tat com.uprfvx.random.randomizers.StarterRandomizer.chooseStartersOfTypes(StarterRandomizer.java:200)\n"
           "\tat com.uprfvx.random.GameRandomizer.maybeRandomizeStarters(GameRandomizer.java:450)\n")
    v = {**rnd.default_values(), "StartersMod": "RANDOM_WITH_TWO_EVOLUTIONS",
         "StartersTypeMod": "FIRE_WATER_GRASS", "StartersNoDualTypes": True, "LimitGens": [3]}
    seen = []
    while less := rnd.relax(v, g, out):
        v = less[0]
        seen.append((v["StartersNoDualTypes"], v["StartersMod"], v["StartersTypeMod"]))
        assert "iniciales" in less[1]
    assert seen == [(False, "RANDOM_WITH_TWO_EVOLUTIONS", "FIRE_WATER_GRASS"),
                    (False, "RANDOM_BASIC", "FIRE_WATER_GRASS"),
                    (False, "COMPLETELY_RANDOM", "FIRE_WATER_GRASS"),
                    (False, "COMPLETELY_RANDOM", "NONE")]
    assert v["LimitGens"] == [3]
    assert rnd.relax(v, g, "ERROR: Could not read source ROM file\n") is None
    assert rnd.relax({**v, "StartersNoDualTypes": True}, g, out.replace(
        "RandomizationException: No valid starters of type FIREfound!", "OutOfMemoryError")) is None
    # Los iniciales elegidos a mano no se cambian nunca
    mine = {**rnd.default_values(), "StartersMod": "CUSTOM", "Starter1": 25, "StartersTypeMod": "UNIQUE"}
    assert rnd.relax(mine, g, out)[0] == {**mine, "StartersTypeMod": "NONE"}


def test_rando_every_level(tmp_path):
    """Con «Evoluciona a otro en cada nivel» se quita lo que hace fallar al randomizador."""
    from pokedex import randomizer as rnd
    g = _cartridge(tmp_path, "heartgold")
    v = {**rnd.default_values(), "StartersMod": "RANDOM_BASIC", "TrainersMod": "RANDOM", "BaseStatisticsMod": "RANDOM",
         "RandomizeWildPokemon": True, "WildPokemonEvolutionMod": "BASIC_ONLY", "SpeciesTypesMod": "RANDOM_FOLLOW_EVOLUTIONS",
         "AbilitiesMod": "RANDOMIZE", **{k: True for k, (_v, new) in rnd.EVERY_LEVEL.items() if new is False}}
    for mode, same in (("RANDOM", True), ("RANDOM_EVERY_LEVEL", False)):
        v["EvolutionsMod"] = mode
        now = rnd.usable_values(v, g)
        assert all((now[k] == v[k]) is same for k in rnd.EVERY_LEVEL if rnd.exists_in(rnd.ALL_OPTS[k], g)), mode
        assert bool(rnd.clashes("TrainersEvolveTheirPokemon", v, g)) is not same
    assert now["StartersMod"] == now["SpeciesTypesMod"] == "COMPLETELY_RANDOM"
    pairs = rnd.to_pairs(now)
    assert "EvosSimilarStrength=false" in pairs and "TrainersEvolveTheirPokemon=false" in pairs
    # En Rojo Fuego, un Pokémon de la 3.ª no cabe en la introducción
    v, fire = {**rnd.default_values(), "RandomizeIntroMon": True}, _cartridge(tmp_path, "firered")
    for gens, fits in (([3], False), ([1, 3], True), ([], True)):
        v["LimitGens"] = gens
        assert rnd.usable_values(v, fire)["RandomizeIntroMon"] is fits
        assert bool(rnd.clashes("RandomizeIntroMon", v, fire)) is not fits
    assert rnd.usable_values({**v, "LimitGens": [3]}, g)["RandomizeIntroMon"]
    # Cambiar solo los niveles conserva lo que sale en cada estación
    line = lambda **k: [p for p in rnd.to_pairs({**rnd.default_values(), **k}) if p.startswith("UseTime")]  # noqa: E731
    assert line(WildLevelModifier=10) == ["UseTimeBasedEncounters=true"]
    assert line() == line(WildLevelModifier=10, RandomizeWildPokemon=True) == ["UseTimeBasedEncounters=false"]
    # Sin ningún Pokémon de un tipo, el randomizador da un NullPointerException en los iniciales
    out = ("ERROR: Could not save ROM: java.lang.NullPointerException: Cannot invoke x\njava.lang.NullPointerException: x\n"
           "\tat com.uprfvx.random.randomizers.StarterRandomizer.chooseTypeForStarters(StarterRandomizer.java:122)\n")
    v = {**rnd.default_values(), "StartersMod": "COMPLETELY_RANDOM", "StartersNoDualTypes": True}
    assert rnd.relax(v, g, out)[0]["StartersNoDualTypes"] is False
    assert rnd.relax(v, g, out.replace("randomizers.StarterRandomizer", "log.Other")) is None
