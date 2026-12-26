"""Pruebas de la automatización del online (lo que se puede probar fuera de Windows)."""
import socket
import struct
import threading

from pokedex import netsetup, online


def _fake_cfg(path, name="AZAHAR"):
    """Un «config» de consola mínimo: cabecera + un bloque de nombre de usuario."""
    data = bytearray(0x4600)
    struct.pack_into("<HH", data, 0, 1, 0x455C)
    struct.pack_into("<IIHH", data, 4, netsetup.USERNAME_BLOCK, 0x455C, 0x1C, 0xE)
    data[0x455C:0x455C + 20] = name.encode("utf-16-le").ljust(20, b"\0")
    path.parent.mkdir(parents=True)
    path.write_bytes(bytes(data))


def test_clean_name():
    assert netsetup.clean_name("Gábrïel Martín!") == "Gabriel Ma"
    assert netsetup.clean_name("ab") == "abTrainer"
    assert netsetup.clean_name("") == "Entrenador"
    assert netsetup.NAME_RE.match(netsetup.clean_name("ñu ñu ñu"))


def test_console_name(tmp_path):
    cfg = tmp_path / netsetup.CFG_PATH
    _fake_cfg(cfg)
    before = cfg.read_bytes()
    assert netsetup.console_name(tmp_path) == "AZAHAR"
    assert netsetup.set_console_name(tmp_path, "Laura")
    assert netsetup.console_name(tmp_path) == "Laura"
    after = cfg.read_bytes()
    assert len(after) == len(before)
    changed = [i for i in range(len(before)) if before[i] != after[i]]
    assert min(changed) >= 0x455C and max(changed) < 0x455C + 0x1C


def test_console_name_missing(tmp_path):
    assert netsetup.console_name(tmp_path) is None
    assert not netsetup.set_console_name(tmp_path, "Laura")


def test_invite_roundtrip_and_old_codes():
    inv = online.Invite("26.10.20.30", 24872, "", "Pokémon X", "Mi red", "pika|chu", "Gabriel")
    back = online.parse_invite(inv.text())
    assert (back.ip, back.port, back.game, back.net, back.host) == \
        ("26.10.20.30", 24872, "Pokémon X", "Mi red", "Gabriel")
    assert back.net_pass == "pika|chu"
    old = online.Invite("26.10.20.30", 24872, "abc", "Pokémon Y").code()
    assert online.parse_invite(old).password == "abc"


def test_probe():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1] - netsetup.PROBE_OFFSET

    def answer():
        conn, _ = srv.accept()
        conn.sendall(netsetup.PROBE_HELLO + b" Sala")
        conn.close()
    threading.Thread(target=answer, daemon=True).start()
    assert netsetup.probe("127.0.0.1", port, 2)
    srv.close()
    assert not netsetup.probe("127.0.0.1", port, 0.5)


def test_switch_invite():
    inv = online.SwitchInvite(online.new_passphrase(), "shield", "Pokémon Escudo", "458752", "77",
                              "Marcos | el \\ de casa")
    assert online.parse_switch_invite(inv.text()) == inv
    assert online.parse_invite(inv.text()) is None
    assert online.parse_switch_invite(online.Invite("26.1.2.3").text()) is None
    bad = online.SwitchInvite("Ryujinx-zz", "shield")
    assert online.parse_switch_invite(bad.code()) is None
    assert online.compatible("sword", "shield") and not online.compatible("sword", "scarlet")


def test_switch_online_flow(tmp_path, monkeypatch):
    """Anfitrión y invitado acaban con la misma clave en su Ryujinx, sin Radmin."""
    import json
    import os
    import types

    import pytest
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pokedex import switch
    from pokedex.catalog import BY_KEY
    from pokedex.config import Config
    from pokedex.romscan import Game
    from pokedex.ui import online_page
    monkeypatch.setattr(online_page.procs, "find", lambda **_k: [])
    asked = []
    monkeypatch.setattr(online_page.QMessageBox, "question", lambda *a, **k: asked.append(a[2])
                        or QtWidgets.QMessageBox.Yes)
    monkeypatch.setattr(online_page.QMessageBox, "warning", lambda *a, **k: asked.append(a[2]))

    def pc(name, key):
        exe = tmp_path / name / "Ryujinx" / "Ryujinx.exe"
        (exe.parent / "portable").mkdir(parents=True)
        exe.write_bytes(b"MZ")
        cfg = tmp_path / name / "config.json"
        cfg.write_text(json.dumps({"roms_dir": str(tmp_path / name), "online_nick": name,
                                   "emulators": {"switch": {"path": str(exe), "args": "{rom}"}}}))
        page = online_page.OnlinePage(Config(cfg))
        page.opened = []
        page.launch_fn = lambda g: (page.opened.append(g.title), (123, True))[1]
        e = BY_KEY[key]
        x = BY_KEY["x"]
        page.set_games([
            Game("3", x.title, "3ds", tmp_path / "x", 6, entry=x, title_id=x.title_ids[0]),
            Game("1", e.title, "switch", tmp_path / "a", 8, entry=e, title_id=e.title_ids[0])])
        return page, exe

    def clave(exe):
        return json.loads((switch.root(exe) / "Config.json").read_text(encoding="utf-8"))[
            "multiplayer_ldn_passphrase"]

    host, host_exe = pc("marcos", "shield")
    assert not host.host_adv.isHidden()
    host.host_game.setCurrentIndex(host.host_game.findData("1"))
    assert host.host_adv.isHidden() and not host.host_steps_sw.isHidden()
    host.start_room()
    assert host.opened == ["Pokémon Escudo"] and not host.hosting()
    guest, guest_exe = pc("ana", "sword")
    guest.paste.setPlainText(host.invite.text())
    assert guest.join_game.currentData() == "1" and guest.join_adv.isHidden()
    guest.join_room()
    assert guest.opened == ["Pokémon Espada"] and not asked
    assert clave(host_exe) == clave(guest_exe) == host.invite.passphrase
    # versión o random distintos: avisa
    guest.switch_invite = types.SimpleNamespace(**{**vars(host.invite), "version": "458752",
                                                   "seed": "5"})
    guest.join_room()
    assert "misma versión" in asked[0] and "random" in asked[0]
    # invitación de Switch con un juego de 3DS elegido
    guest.join_game.setCurrentIndex(guest.join_game.findData("3"))
    n = len(guest.opened)
    guest.join_room()
    assert len(guest.opened) == n and "Pokémon Escudo" in asked[-1]
    # una de 3DS vuelve a enseñar lo de 3DS
    guest.paste.setPlainText(online.Invite("26.1.2.3").text())
    assert not guest.join_adv.isHidden() and guest.switch_invite is None
    host.stop_room()
    assert host.host_stack.currentIndex() == 0
    for p in (host, guest):
        p.timer.stop()
        p.deleteLater()
    app.processEvents()


def test_first_run_creates_azahar_config(tmp_path):
    import sys

    import pytest

    from pokedex.config import Config
    if sys.platform == "win32":
        pytest.skip("usa un script como Azahar")
    user = tmp_path / "user"
    exe = tmp_path / "azahar"
    target = user / netsetup.CFG_PATH
    _fake_cfg(tmp_path / "plantilla" / "config")
    exe.write_text(f'#!/bin/sh\nmkdir -p "{target.parent}"\ncp "{tmp_path}/plantilla/config" "{target}"\nexec sleep 30\n')
    exe.chmod(0o755)
    (tmp_path / "config.json").write_text(
        '{"online_nick": "Marcos", "azahar_user_dir": "%s", "emulators": {"3ds": {"path": "%s"}}}' % (user, exe))
    cfg = Config(tmp_path / "config.json")
    assert netsetup.needs_first_run(cfg)
    assert netsetup.first_run(cfg, 5) and not netsetup.needs_first_run(cfg)
    done = netsetup.prepare_azahar(cfg, "127.0.0.1", 24872)
    assert done["ini"] and done["name"] and netsetup.console_name(user) == "Marcos"
    ini = (user / "config" / "qt-config.ini").read_text()
    assert netsetup.CONNECT_HOTKEY in ini and "Multiplayer\\ip=127.0.0.1" in ini
