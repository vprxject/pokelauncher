"""Ryujinx portable: claves y firmware."""
import pytest
import hashlib
import os
import time
import zipfile
from pathlib import Path

from pokedex import switch, switch_find, swsh


@pytest.fixture
def ryu(tmp_path):
    exe = tmp_path / "Ryujinx" / "Ryujinx.exe"
    (exe.parent / "portable").mkdir(parents=True)
    exe.write_bytes(b"MZ")
    return exe


def test_keys(ryu, tmp_path):
    assert not switch.keys_ok(ryu)
    keys = tmp_path / "mis" / "prod.keys"
    keys.parent.mkdir()
    keys.write_text("header_key = 00\n")
    (keys.parent / "title.keys").write_text("0100 = 00\n")
    assert switch.import_keys(ryu, keys) == ["prod.keys", "title.keys"]
    assert switch.keys_ok(ryu)
    assert (ryu.parent / "portable" / "system" / "title.keys").exists()
    bad = tmp_path / "otro.txt"
    bad.write_text("x")
    with pytest.raises(ValueError):
        switch.import_keys(ryu, bad)


def test_firmware_and_saves(ryu):
    assert not switch.firmware_ok(ryu)
    reg = ryu.parent / "portable" / "bis" / "system" / "Contents" / "registered"
    (reg / "abc.nca").mkdir(parents=True)
    assert switch.firmware_ok(ryu)
    assert switch.save_dir(ryu) == ryu.parent / "portable" / "bis" / "user" / "save"
    with pytest.raises(ValueError):
        switch.install_firmware(ryu, ryu.parent / "nada.txt")


def test_game_dir(ryu, tmp_path):
    import json
    cfg = switch.root(ryu) / "Config.json"
    games = tmp_path / "mis juegos"
    assert not cfg.exists()                       # Ryujinx sin abrir nunca
    assert switch.add_game_dir(ryu, games)
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["game_dirs"] == [str(games)] and data["version"] >= 71
    data["game_dirs"], data["res_scale"] = ["otra"], 2
    cfg.write_text(json.dumps(data), encoding="utf-8")
    assert switch.add_game_dir(ryu, games) and switch.add_game_dir(ryu, games)
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["game_dirs"] == ["otra", str(games)] and data["res_scale"] == 2
    cfg.write_text("{roto", encoding="utf-8")     # no se pisa lo que no se entiende
    assert not switch.add_game_dir(ryu, games) and cfg.read_text() == "{roto"


def test_no_update_prompt(ryu):
    import json
    cfg = switch.root(ryu) / "Config.json"
    switch.no_update_prompt(ryu)                  # nunca abierta: configuración de fábrica
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["update_checker_type"] == "CheckInBackground"
    data["update_checker_type"], data["res_scale"] = "PromptAtStartup", 3
    cfg.write_text(json.dumps(data), encoding="utf-8")
    switch.no_update_prompt(ryu)
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["update_checker_type"] == "CheckInBackground" and data["res_scale"] == 3
    assert data["show_confirm_exit"] is False     # sin pregunta: el launcher puede cerrarla
    data["show_confirm_exit"] = True
    cfg.write_text(json.dumps(data), encoding="utf-8")
    switch.no_update_prompt(ryu)
    assert json.loads(cfg.read_text(encoding="utf-8"))["show_confirm_exit"] is False


def test_room(ryu):
    import json
    assert switch.set_room(ryu, "Ryujinx-0a1b2c3d")
    data = json.loads((switch.root(ryu) / "Config.json").read_text(encoding="utf-8"))
    assert (data["multiplayer_mode"], data["multiplayer_ldn_passphrase"],
            data["multiplayer_disable_p2p"]) == (1, "Ryujinx-0a1b2c3d", True)


def test_game_version(ryu, tmp_path):
    tid = "01008DB008C2C000"
    assert switch.game_version(ryu, tmp_path, tid) == "0"
    upd = tmp_path / "Shield (Update 1.3.2)[01008DB008C2C800][v458752].nsp"
    upd.write_bytes(b"PFS0")
    assert switch.game_version(ryu, tmp_path, tid) == "458752"
    switch.use_update(ryu, tid, upd)
    assert switch.game_version(ryu, "", tid) == "458752"


# --- detección automática -------------------------------------------------------------------------
FIXTURE = Path(__file__).parent / "data" / "swsh_prueba.zip"


def key_text(level):
    lines = ["header_key = " + "0" * 64] + [f"master_key_{n:02x} = " + "0" * 32
                                            for n in range(level + 1)]
    return "\n".join(lines)


def firmware(folder, n=5, style="suelto"):
    """Archivos inventados con el nombre que tendrían en un firmware: el de su SHA-256."""
    folder.mkdir(parents=True, exist_ok=True)
    for k in range(n):
        data = f"{folder.name}-{k}".encode()
        name = hashlib.sha256(data).hexdigest()[:32]
        if style == "suelto":
            (folder / f"{name}{'.cnmt' if k % 2 else ''}.nca").write_bytes(data)
        else:
            (folder / f"{name}.nca").mkdir()
            (folder / f"{name}.nca" / "00").write_bytes(data)
    return folder


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """Un PC de mentira: nada de mirar en el de verdad."""
    home = tmp_path / "casa"
    for d in ("Downloads", "Desktop", "roms", "AppData/Roaming"):
        (home / d).mkdir(parents=True)
    monkeypatch.setattr(switch_find, "expand", lambda p: Path(p.replace(
        "%APPDATA%", str(home / "AppData" / "Roaming"))))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(switch_find, "MIN_NCAS", 5)
    monkeypatch.setattr(switch_find, "ZIP_SIZES", (0, 10**6))
    monkeypatch.setattr(switch_find, "places", lambda roms="": [home / "roms", home / "Downloads",
                                                                home / "Desktop"])
    monkeypatch.setattr(switch_find, "everywhere", lambda: [home])
    monkeypatch.setattr(switch, "DATA_DIR", home / "launcher" / "data")
    return home


def test_auto_setup_from_downloads(ryu, pc):
    where = switch_find.places()
    r = switch.auto_setup(ryu, where)
    assert not r.keys and not r.firmware and not r.errors          # carpetas vacías
    (pc / "Downloads" / "mis claves").mkdir()
    (pc / "Downloads" / "prod.keys").write_text("<html>no es</html>")
    (pc / "Downloads" / "mis claves" / "prod.keys").write_text(key_text(3))
    (pc / "Desktop" / "prod.keys").write_text(key_text(9))         # más nuevas: ganan
    firmware(pc / "Downloads" / "Firmware.18.0.0")
    new = firmware(pc / "Downloads" / "Firmware.20.5.0" / "Firmware.20.5.0")
    r = switch.auto_setup(ryu, where)
    assert r.keys == pc / "Desktop" / "prod.keys" and r.firmware == new
    assert switch.keys_ok(ryu) and switch.firmware_ok(ryu)
    reg = switch.root(ryu) / switch_find.REGISTERED
    names = {p.name for p in reg.iterdir()}
    assert len(names) == 5 and all(len(n) == 36 and (reg / n / "00").is_file() for n in names)
    assert len(list(new.iterdir())) == 5 and (pc / "Desktop" / "prod.keys").exists()


def test_auto_setup_from_other_launcher_and_emulator(ryu, pc):
    other = pc / "Desktop" / "pokelauncher" / "v1.6.0" / "portable-win64" / "PokeLauncher"
    data = other / "emuladores" / "Ryujinx" / "portable"
    (data / "system").mkdir(parents=True)
    (data / "system" / "prod.keys").write_text(key_text(2))
    reg = firmware(data / switch_find.REGISTERED, style="carpeta")
    firmware(pc / "Downloads" / "Firmware.20.5.0")
    r = switch.auto_setup(ryu, switch_find.places())
    assert r.keys == data / "system" / "prod.keys" and r.firmware == reg
    assert switch.firmware_ok(ryu)


def test_auto_setup_from_appdata(ryu, pc):
    data = pc / "AppData" / "Roaming" / "Ryujinx"
    (data / "system").mkdir(parents=True)
    (data / "system" / "prod.keys").write_text(key_text(2))
    firmware(data / switch_find.REGISTERED, style="carpeta")
    r = switch.auto_setup(ryu, [])
    assert r.keys and r.firmware and switch.keys_ok(ryu) and switch.firmware_ok(ryu)


def test_damaged_firmware_falls_back(ryu, pc):
    bad = firmware(pc / "Downloads" / "Firmware 20.0.0")
    next(bad.iterdir()).write_bytes(b"cortado")
    src = firmware(pc / "tmp")
    good = pc / "Downloads" / "Firmware 19.0.1.zip"
    with zipfile.ZipFile(good, "w") as z:
        for p in src.iterdir():
            z.write(p, "dentro/" + p.name)
    (pc / "Downloads" / "roto.zip").write_bytes(b"PK roto")
    r = switch.auto_setup(ryu, switch_find.places())
    assert r.firmware == good and len(r.errors) == 1 and "dañado" in r.errors[0]
    before = {p.name for p in (switch.root(ryu) / switch_find.REGISTERED).iterdir()}
    with pytest.raises(ValueError):                                # el que ya funciona se queda
        switch.put_firmware(ryu, bad)
    with pytest.raises(switch.Cancelled):
        switch.put_firmware(ryu, src, lambda: True)
    contents = switch.root(ryu) / switch_find.REGISTERED.parent
    assert {p.name for p in (contents / "registered").iterdir()} == before
    assert [p.name for p in contents.iterdir()] == ["registered"]


def test_firmware_waits_for_ryujinx(ryu, pc, monkeypatch):
    firmware(pc / "Downloads" / "fw")
    monkeypatch.setattr(switch.procs, "find", lambda **k: [(1, "x")])
    r = switch.auto_setup(ryu, switch_find.places())
    assert r.open and not switch.firmware_ok(ryu)


def test_scan_skips_links_and_depth(pc):
    deep = pc / "Downloads" / "a" / "b" / "c" / "d" / "e"
    deep.mkdir(parents=True)
    (deep / "prod.keys").write_text(key_text(1))
    os.symlink(pc, pc / "Downloads" / "bucle")
    assert switch_find.scan([pc / "Downloads", pc / "no existe"], emulators=False).keys == []


# --- ventanas ---------------------------------------------------------------------------------------
@pytest.fixture
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from pokedex.ui import theme
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    return a


def wait(app, cond, seconds=15):
    end = time.time() + seconds
    while not cond() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert cond()


def test_setup_window(app, ryu, pc, monkeypatch):
    from pokedex.ui.switch_dialogs import SwitchSetupDialog
    dlg = SwitchSetupDialog(ryu)
    wait(app, lambda: not dlg.busy)
    assert "No encuentro las claves ni el firmware" in dlg.note.text.text()
    (pc / "Downloads" / "prod.keys").write_text(key_text(4))
    firmware(pc / "Downloads" / "fw")
    running = [(1, "x")]
    monkeypatch.setattr(switch.procs, "find", lambda **k: running)
    dlg.search()
    wait(app, lambda: not dlg.busy)
    assert dlg.waiting and "Ciérralo" in dlg.note.text.text()
    running.clear()                                                # al cerrar Ryujinx sigue solo
    wait(app, dlg.ready)
    wait(app, lambda: not dlg.busy)
    assert "Ya puedes jugar" in dlg.note.text.text() and dlg.done_btn.text() == "Listo"
    dlg.accept()


class Game:
    title, title_id = "Pokémon Escudo", swsh.SHIELD

    def __init__(self, folder):
        self.rom_path = folder / "Pokemon Shield.xci"


def extract(folder):
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(folder)


def extract_dialog(ryu, pc, both=False):
    from pokedex.ui.switch_dialogs import ExtractDialog
    dlg = ExtractDialog(ryu, Game(pc / "roms"), "", both)
    dlg.timer.setInterval(50)
    return dlg


def done_ok():
    return not swsh.missing(switch.data_dir(swsh.SHIELD))


def test_romfs_already_in_roms_folder(app, ryu, pc):
    """Pasó de verdad: la carpeta elegida al extraer fue la de las ROMs."""
    extract(pc / "roms")
    dlg = extract_dialog(ryu, pc)
    wait(app, lambda: dlg.finished)
    assert done_ok() and (pc / "roms" / "bin").is_dir() and "roms" in dlg.state.text.text()
    dlg.accept()


@pytest.mark.parametrize("where", [
    "AppData/Roaming/Ryujinx/bis/system/Contents/registered",      # le pasó en su otro PC
    "Videos/mis cosas/a/b/salida"])
def test_romfs_in_odd_places(app, ryu, pc, where):
    folder = firmware(pc / where, style="carpeta")
    dlg = extract_dialog(ryu, pc)
    wait(app, lambda: "No está en este PC" in dlg.state.text.text())
    extract(folder)
    wait(app, lambda: dlg.finished)
    assert done_ok() and (folder / "bin").is_dir() and switch_find._is_firmware_dir(folder)
    dlg.accept()


def test_randomized_mod_is_not_the_game(pc):
    extract(pc / "Downloads" / "mods" / "contents" / "x" / "romfs")
    assert not switch_find.scan([pc], emulators=False, depth_max=8).romfs


@pytest.mark.parametrize("update", [True, False])
def test_romfs_in_downloads_with_ryujinx_open(app, ryu, pc, monkeypatch, update):
    from pokedex.ui.switch_dialogs import ExtractDialog
    monkeypatch.setattr(switch.procs, "find", lambda **k: [(1, "x")])
    dlg = ExtractDialog(ryu, Game(pc / "roms"), "", False, None, update)
    dlg.timer.setInterval(50)
    assert dlg.open_btn.isVisibleTo(dlg) == update
    wait(app, lambda: "No está en este PC" in dlg.state.text.text())
    extract(pc / "Downloads")
    wait(app, lambda: dlg.finished)
    assert done_ok() and not dlg.open_btn.isVisibleTo(dlg)
    dlg.accept()


def test_little_space_is_said(app, ryu, pc, monkeypatch):
    from types import SimpleNamespace

    from pokedex.ui import switch_dialogs as sd
    monkeypatch.setattr(sd.shutil, "disk_usage", lambda p: SimpleNamespace(free=3 * 2**30))
    asked = []
    monkeypatch.setattr(sd.QMessageBox, "question",
                        lambda *a: asked.append(a[2]) or sd.QMessageBox.No)
    extract(pc / "Downloads")
    (pc / "Downloads" / swsh.SHOP).unlink()
    dlg = extract_dialog(ryu, pc)
    wait(app, lambda: "quedan 3 GB" in dlg.state.text.text() and "shop_data" in dlg.state.text.text())
    dlg._open()
    assert "quedan 3 GB" in asked[0] and not (switch.root(ryu) / "Config.json").exists()


def test_search_error_is_shown(app, ryu, pc, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("disco raro")
    monkeypatch.setattr(switch_find, "scan", broken)
    dlg = extract_dialog(ryu, pc)
    wait(app, lambda: "disco raro" in dlg.state.text.text())


def test_romfs_extracted_with_window_open(app, ryu, pc, monkeypatch):
    running = [(1, "x")]
    monkeypatch.setattr(switch.procs, "find", lambda **k: running)
    dlg = extract_dialog(ryu, pc, both=True)
    wait(app, lambda: "No está en este PC" in dlg.state.text.text())
    extract(dlg.folder)                                            # en la ruta copiada
    wait(app, lambda: "ciérralo" in dlg.state.text.text())
    assert not dlg.finished
    running.clear()
    wait(app, lambda: dlg.finished)
    assert done_ok() and not dlg.folder.exists()                   # los 15 GB, fuera


def test_romfs_doubt_and_problems(app, ryu, pc):
    extract(pc / "Downloads" / "romfs")
    personal = pc / "Downloads" / "romfs" / swsh.PERSONAL
    whole = personal.read_bytes()
    personal.write_bytes(whole[:0xB0 * 10])                        # sin la actualización
    dlg = extract_dialog(ryu, pc, both=True)
    wait(app, lambda: "versión anterior" in dlg.state.text.text())
    personal.unlink()
    wait(app, lambda: "personal_total.bin" in dlg.state.text.text())
    personal.write_bytes(whole)
    os.utime(personal, (1, 1))
    wait(app, lambda: "Espada y Escudo" in dlg.state.text.text())  # no se sabe de cuál es
    assert dlg.use_btn.isVisibleTo(dlg) and dlg.open_btn.isVisibleTo(dlg) and not dlg.finished
    dlg.use_btn.click()
    wait(app, lambda: dlg.finished)
    assert done_ok()
    dlg.accept()


def test_data_from_other_launcher(app, ryu, pc):
    """Los datos ya preparados de otra versión del launcher valen, pero solo los del mismo juego."""
    old = pc / "Desktop" / "viejo" / "PokeLauncher"
    (old / "emuladores").mkdir(parents=True)
    extract(old / "data" / "switch" / swsh.SWORD / "datos")
    where = [pc / "Desktop"]
    assert [t for _p, t in switch_find.scan(where, emulators=False).romfs] == [swsh.SWORD]
    dlg = extract_dialog(ryu, pc, both=True)
    wait(app, lambda: "No está en este PC" in dlg.state.text.text())
    extract(old / "data" / "switch" / swsh.SHIELD / "datos")
    wait(app, lambda: dlg.finished)
    assert done_ok()
    dlg.accept()


def test_real_places(app, tmp_path):
    got = switch_find.places(tmp_path)
    assert got[0] == tmp_path and Path.home() not in got[3:]
