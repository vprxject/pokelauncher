"""Recorrido completo de 3DS: automática, router y Radmin (router, sala y puente de mentira)."""
import json
import os
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from pokedex import online, upnp  # noqa: E402
from pokedex.catalog import BY_KEY  # noqa: E402
from pokedex.config import Config  # noqa: E402
from pokedex.romscan import Game  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="usa un script como sala")
MAP = upnp.Mapping("http://192.168.1.1/ctl", "s", "192.168.1.50", 24872, 24872, "85.10.20.30")


@pytest.fixture
def world(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pokedex.ui import online_page
    room = tmp_path / "azahar-room"
    room.write_text('#!/bin/sh\necho "$@" > "$(dirname "$0")/args"\nread x\n')
    room.chmod(0o755)
    (tmp_path / "azahar").write_text("")
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"online_nick": "JUGADOR", "online_modo": "router", "emulators": {
        "3ds": {"path": str(tmp_path / "azahar"), "args": "{rom}"}}}))
    calls = {"closed": [], "connect": [], "boxes": []}
    monkeypatch.setattr(online_page, "DATA_DIR", tmp_path)
    monkeypatch.setattr(online, "local_ips", lambda: [("Wi-Fi", "192.168.1.50")])
    monkeypatch.setattr(upnp, "open_port", lambda port, ips, timeout=3: MAP)
    monkeypatch.setattr(upnp, "close_port", lambda m, t=3: calls["closed"].append(m) or True)
    monkeypatch.setattr(online_page.netsetup, "auto_connect",
                        lambda pid, ip, port, password="": calls["connect"].append(password) or "ok")

    monkeypatch.setattr(upnp, "main_ip", lambda: "192.168.1.50")
    monkeypatch.setattr(upnp, "gateway", lambda ip: "192.168.1.1")
    monkeypatch.setattr(upnp, "public_ip", lambda: "85.10.20.30")

    def wait(cond, secs=5):
        end = time.time() + secs
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.01)
        assert cond()

    pages = []

    def make():
        page = online_page.OnlinePage(Config(cfg))
        page.launch_fn = lambda g: (123, True)
        x = BY_KEY["x"]
        page.set_games([Game("3", x.title, "3ds", tmp_path / "x", 6, entry=x, title_id=x.title_ids[0])])
        pages.append(page)
        return page
    yield make, wait, calls, tmp_path, online_page
    for p in pages:
        p.shutdown()
    app.processEvents()


def test_direct_host_and_guest(world, monkeypatch):
    make, wait, calls, tmp, _mod = world
    host = make()
    host.start_room()
    wait(lambda: host.room is not None and calls["connect"])
    inv = online.parse_invite(host.invite.text())
    assert inv.direct and (inv.ip, inv.port) == ("85.10.20.30", 24872) and len(inv.password) == 8
    assert calls["connect"] == [inv.password]
    wait(lambda: (tmp / "args").exists())
    assert f"--password {inv.password}" in (tmp / "args").read_text()
    assert Config(host.config.path).data["online_puerto"]["ext_port"] == 24872

    guest = make()                                   # al abrir otro launcher, cierra lo pendiente
    wait(lambda: calls["closed"])
    calls["closed"].clear()
    asked = []
    monkeypatch.setattr(upnp, "room_answers", lambda ip, port, t=5: asked.append(ip) or True)
    guest.paste.setPlainText(host.invite.text())
    assert guest.radmin_hint.isHidden()
    guest.join_room()
    wait(lambda: len(calls["connect"]) == 2)
    assert asked == ["85.10.20.30"] and calls["connect"][1] == inv.password

    host.stop_room()
    wait(lambda: calls["closed"] and host.room is None)
    assert host.config.data["online_puerto"] == {} and host.mapping is None


def test_guest_falls_back_to_radmin_address(world, monkeypatch):
    make, wait, calls, _tmp, _mod = world
    guest = make()
    monkeypatch.setattr(upnp, "room_answers", lambda ip, port, t=5: ip.startswith("26."))
    inv = online.Invite("85.10.20.30", 30000, "ab", "Pokémon X", direct=True, backup="26.1.2.3:24872")
    guest.paste.setPlainText(inv.code())
    guest.join_room()
    wait(lambda: calls["connect"])
    assert guest._join_ip_used == "26.1.2.3"
    monkeypatch.setattr(upnp, "room_answers", lambda ip, port, t=5: False)
    guest.join_room()
    wait(lambda: not guest.busy)
    assert len(calls["connect"]) == 1 and "no contesta" in guest.join_info.text.text()
    assert guest.guide.why == "silent"
    monkeypatch.setattr(upnp, "room_answers", lambda ip, port, t=5: True)
    guest.guide.main_btn.click()                     # «Volver a probar»
    wait(lambda: len(calls["connect"]) == 2)
    assert guest.guide is None


def fail(monkeypatch, why):
    def no(port, ips, timeout=3):
        raise upnp.UpnpError(why)
    monkeypatch.setattr(upnp, "open_port", no)


def ids(page):
    return [s.id for s in page.guide.guide.steps]


def test_never_goes_to_radmin_without_telling(world, monkeypatch):
    """Aunque Radmin ya esté conectado, primero sale la guía; Radmin solo si se elige."""
    make, wait, _calls, _tmp, _mod = world
    fail(monkeypatch, "cgnat")
    monkeypatch.setattr(online, "local_ips", lambda: [("Radmin VPN", "26.10.20.30")])
    host = make()
    host.start_room()
    wait(lambda: host.guide)
    assert host.room is None and ids(host) == ["auto", "friend", "radmin"]
    assert "comparte" in host.guide.guide.short.lower()
    host.guide._go(2)
    host.guide.main_btn.click()
    wait(lambda: host.room is not None)
    assert host.invite.ip == "26.10.20.30" and not host.invite.direct and host.guide is None
    assert host.host_note.isHidden()


def test_guide_follows_what_happens(world, monkeypatch):
    """Sigue igual, cambia la causa y, al arreglarse, la sala se abre sola."""
    make, wait, _calls, _tmp, _mod = world
    fail(monkeypatch, "no_router")
    host = make()
    host.start_room()
    wait(lambda: host.guide)
    d = host.guide
    d._go(2)
    assert d.step.id == "upnp" and d.router_btn
    d.main_btn.click()
    assert not d.main_btn.isEnabled()
    wait(lambda: not d.busy)
    assert "Sigue igual" in d.said.text.text() and d.step.id == "upnp"
    fail(monkeypatch, "double")
    d.main_btn.click()
    wait(lambda: not d.busy)
    assert "otro" in d.said.text.text() and d.why == "double" and d.index == 0
    # se cierra: queda el aviso y vuelve a la misma solución
    d._go(2)
    d.reject()
    assert host.guide is None and not host.host_note.isHidden() and host.host_btn.isEnabled()
    host._reopen_guide()
    assert host.guide.step.id == "double"
    monkeypatch.setattr(upnp, "open_port", lambda port, ips, timeout=3: MAP)
    host.guide.main_btn.click()
    wait(lambda: host.room is not None)
    assert host.guide is None and host.invite.direct and host.host_note.isHidden()


def test_closing_the_guide_cancels_the_retry(world, monkeypatch):
    make, wait, calls, _tmp, _mod = world
    fail(monkeypatch, "refused")
    host = make()
    host.start_room()
    wait(lambda: host.guide)
    host.guide._go(2)
    monkeypatch.setattr(upnp, "open_port", lambda port, ips, timeout=3: time.sleep(0.2) or MAP)
    host.guide.main_btn.click()
    host.guide.reject()
    wait(lambda: calls["closed"] and not host.busy)
    assert host.room is None and calls["closed"] == [MAP] and host.host_btn.isEnabled()


def test_rule_opened_by_hand(world, monkeypatch):
    """Con la regla puesta a mano va directa, se recuerda y avisa si el PC cambia de IP."""
    make, wait, _calls, _tmp, _mod = world
    fail(monkeypatch, "no_router")
    host = make()
    host.start_room()
    wait(lambda: host.guide)
    host.guide._go(3)
    assert dict(host.guide.step.values)["IP de tu PC"] == "192.168.1.50"
    host.guide.main_btn.click()
    wait(lambda: host.room is not None)
    assert host.invite.direct and host.invite.ip == "85.10.20.30" and len(host.invite.password) == 8
    assert Config(host.config.path).data["online_manual"] == {"ip": "192.168.1.50", "port": 24872}

    # su amigo no entra y en el router sale otra IP: la regla no sirve
    host._friend_cant()
    assert ids(host) == ["invite", "rule", "friend", "radmin"]
    host.guide._go(1)
    assert "85.10." in host.guide.step.lines[2] and "20.30" not in host.guide.step.lines[2]
    host.guide.extra_btn.click()
    assert host.guide.why == "cgnat" and host.room is None
    assert Config(host.config.path).data["online_manual"] == {}
    host.guide.reject()

    host.config.data["online_manual"] = {"ip": "192.168.1.50", "port": 24872}
    monkeypatch.setattr(upnp, "main_ip", lambda: "192.168.1.77")
    host.start_room()
    wait(lambda: host.guide)
    assert host.guide.why == "moved" and "192.168.1.50" in host.guide.text.text()
    host.guide.main_btn.click()
    wait(lambda: host.room is not None)
    assert host.config.data["online_manual"]["ip"] == "192.168.1.77"


LINE = ("[  12.345678] Network <Info> network\\room.cpp:Network::Room::RoomImpl::SendStatusMessage:793: "
        "[127.0.0.1] {} has {}.\n")


class FakeRoom:
    """Una sala que escribe en su registro lo que se le diga."""
    text = ""

    def readAllStandardOutput(self):
        return self.text.encode()


def test_room_log_from_the_real_program(world):
    """Las líneas de azahar-room 2126.2 llevan delante el archivo y la función: solo vale el nombre."""
    make, _wait, _calls, _tmp, _mod = world
    host = make()
    host.resize(1280, 650)
    real, host.room = host.room, FakeRoom()
    host.host_stack.setCurrentIndex(1)
    host._live_mode(False)
    host.show()
    host._host_connected("error", {"name": True})
    assert "Aceptar" in host.host_status.text.text()
    host.room.text = LINE.format("JUGADOR", "joined") + LINE.format("Amigo-1", "joined")
    host._room_output()
    assert host.players == ["JUGADOR", "Amigo-1"]
    assert "conectado" in host.host_status.text.text()        # lo ha arreglado a mano
    assert "Amigo-1 está" in host.stage.sub.text()
    host.room.text = LINE.format("Amigo-1", "left")
    host._room_output()
    assert host.players == ["JUGADOR"]
    host._host_connected("error", {"name": True})             # la sala ya te ve dentro
    assert "conectado" in host.host_status.text.text()
    host.players_label.setText("x" * 200)                     # ni así se corta la columna
    app = QtWidgets.QApplication.instance()
    for _ in range(5):
        app.processEvents()
    scroll = host.host_stack.widget(1).scroll
    assert scroll.widget().width() <= scroll.viewport().width()
    host.room = real


def test_connect_keys_clear_what_was_typed():
    """Se pulsa como en el diálogo de Azahar con una «a» colada: quedan los datos buenos."""
    from pokedex import netsetup as n
    fields, at, ctrl, selected, pressed = ["127.0.0.1a", "24872", "JUGADOR", "zz"], 0, False, False, 0
    for code, up, text in n.connect_keys("26.1.2.3", 24999, "c4fe"):
        if not text and code == n.VK_CONTROL:
            ctrl = not up
        elif up:
            continue
        elif text:
            fields[at] += chr(code)
        elif code == n.VK_A and ctrl:
            selected = True
        elif code == n.VK_DELETE and selected:
            fields[at], selected = "", False
        elif code == n.VK_TAB:
            at += 1
        elif code == n.VK_RETURN:
            pressed += 1
    assert fields == ["26.1.2.3", "24999", "JUGADOR", "c4fe"] and pressed == 1


def test_no_network(world, monkeypatch):
    make, wait, _calls, _tmp, _mod = world
    fail(monkeypatch, "no_router")
    monkeypatch.setattr(upnp, "main_ip", lambda: None)
    host = make()
    host.start_room()
    wait(lambda: host.guide)
    assert host.guide.why == "offline" and "radmin" not in ids(host)


def test_guest_creates_the_room_instead(world, bridge):
    """Invitación por Radmin: antes de instalar nada se prueba a crearla al revés."""
    make, wait, _calls, _tmp, _mod = world
    guest = make()
    guest.paste.setPlainText(online.Invite("26.1.2.3", 24872, "", "Pokémon X").code())
    assert "crear tú la sala" in guest.radmin_hint.text.text()
    guest.join_room()
    assert guest.guide.why == "needs_radmin" and guest.room is None
    guest.guide.main_btn.click()
    wait(lambda: guest.room is not None)
    assert guest.invite.tunnel == TUNNEL


# --- conexión automática ----------------------------------------------------------------------------
TUNNEL = "ab" * 32 + "@https://euw1-1.relay.example./"


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    """Un puente de mentira: hace lo que diga el archivo «modo» y se cierra al cerrarle la entrada."""
    from pokedex import bridge as mod
    exe, mode = tmp_path / "pokepuente", tmp_path / "modo"
    exe.write_text(f"""#!/bin/sh
echo "$@" >> "{tmp_path}/puente-args"
m=$(cat "{mode}")
[ "$m" = ok ] || [ "$m" = corta ] || {{ echo "ERROR $m"; exit 1; }}
[ "$1" = sala ] && echo "LISTO {TUNNEL.replace('@', ' ')}" || echo "PUERTO 24999"
[ "$m" = corta ] && {{ sleep 1; exit 0; }}
read x; echo fin >> "{tmp_path}/puente-args"
""")
    exe.chmod(0o755)
    mode.write_text("ok")
    monkeypatch.setattr(mod, "EXE", exe)
    return mode


def ask(page, wait, key, always=False):
    page.mode_box.setCurrentIndex(page.mode_box.findData("preguntar"))
    page.start_room()
    dlg = page.asking
    assert dlg.isVisible() and page.room is None
    dlg.always.setChecked(always)
    dlg.buttons[key].click()


def test_automatic_room_asks_nothing_else(world, bridge, monkeypatch):
    """Se elige Automático: ni router, ni cortafuegos, ni IP en la invitación. El otro solo la pega."""
    make, wait, calls, tmp, mod = world
    fail(monkeypatch, "no_router")
    monkeypatch.setattr(mod.netsetup, "firewall_ready", lambda *a: pytest.fail("no hace falta"))
    host = make()
    ask(host, wait, "iroh", always=True)
    wait(lambda: host.room is not None and calls["connect"])
    assert Config(host.config.path).data["online_modo"] == "iroh"
    assert host.probe_server is None and host.guide is None
    text = host.invite.text()
    inv = online.parse_invite(text)
    assert inv.tunnel == TUNNEL and inv.ip == "" and len(inv.password) == 8
    assert inv.password == calls["connect"][0]
    assert "192.168" not in text and "IP " not in text
    assert host.invite == inv

    guest = make()
    monkeypatch.setattr(mod.upnp, "room_answers", lambda ip, port, t=5: (ip, port) == ("127.0.0.1", 24999))
    guest.paste.setPlainText(text)
    assert guest.radmin_hint.isHidden() and guest.join_adv.isHidden()
    guest.join_room()
    wait(lambda: len(calls["connect"]) == 2)
    assert (guest._join_ip_used, guest._join_port_used) == ("127.0.0.1", 24999)
    wait(lambda: guest.joined)

    host.stop_room()
    wait(lambda: host.room is None)
    assert host.host_link is None and "fin" in (tmp / "puente-args").read_text()


def test_radmin_when_chosen(world, bridge, monkeypatch):
    make, wait, _calls, tmp, _mod = world
    monkeypatch.setattr(online, "local_ips", lambda: [("Radmin VPN", "26.10.20.30")])
    host = make()
    ask(host, wait, "radmin")
    wait(lambda: host.room is not None)
    assert host.invite.ip == "26.10.20.30" and not host.invite.tunnel
    assert not (tmp / "puente-args").exists()
    assert host.config.data["online_modo"] == "preguntar"       # no ha marcado «usar siempre»


def test_closing_the_question_does_nothing(world, bridge):
    make, _wait, _calls, _tmp, _mod = world
    host = make()
    host.mode_box.setCurrentIndex(0)
    host.start_room()
    host.asking.reject()
    assert host.room is None and not host.busy and host.host_btn.isEnabled()


def test_automatic_down_never_jumps_to_radmin(world, bridge, monkeypatch):
    """Sin servidores de iroh: guía, y Radmin o el router solo si se eligen."""
    make, wait, _calls, _tmp, mod = world
    bridge.write_text("sin_repetidor")
    host = make()
    ask(host, wait, "iroh")
    wait(lambda: host.guide)
    assert host.guide.why == "no_auto" and ids(host) == ["net", "router", "radmin"]
    assert host.room is None and host.host_link is None
    host.guide.main_btn.click()                      # sigue caído
    wait(lambda: host.guide and "Sigue igual" in host.guide.said.text.text())
    host.guide._go(1)
    host.guide.main_btn.click()                      # con el router
    wait(lambda: host.room is not None)
    assert host.invite.direct and not host.invite.tunnel
    host.stop_room()
    ask(host, wait, "iroh")
    wait(lambda: host.guide)
    bridge.write_text("ok")
    host.guide.main_btn.click()                      # ya ha vuelto
    wait(lambda: host.room is not None)
    assert host.invite.tunnel and host.guide is None


def test_bridge_missing_or_no_network(world, bridge, monkeypatch, tmp_path):
    from pokedex import bridge as br
    make, wait, _calls, _tmp, _mod = world
    monkeypatch.setattr(br, "EXE", tmp_path / "no-esta")
    host = make()
    ask(host, wait, "iroh")
    wait(lambda: host.guide)
    assert host.guide.why == "no_bridge" and "antivirus" in host.guide.text.text()
    host.guide.reject()
    monkeypatch.setattr(upnp, "main_ip", lambda: None)
    ask(host, wait, "iroh")
    wait(lambda: host.guide)
    assert host.guide.why == "offline"


def test_bridge_cut_with_the_room_open(world, bridge, monkeypatch):
    make, wait, calls, _tmp, mod = world
    bridge.write_text("corta")
    host = make()
    ask(host, wait, "iroh")
    wait(lambda: host.room is not None)
    wait(lambda: "Se ha cortado" in host.host_status.text.text())
    assert host.room is not None                     # la sala no se cierra sola: puede haber partida
    guest = make()
    monkeypatch.setattr(mod.upnp, "room_answers", lambda *a: True)
    guest.paste.setPlainText(host.invite.text())
    guest.join_room()
    wait(lambda: "Se ha cortado" in guest.join_info.text.text())
    assert guest.join_btn.isEnabled() and guest.guest_link is None


def test_guest_when_the_friend_is_gone(world, bridge):
    make, wait, calls, _tmp, _mod = world
    bridge.write_text("no_contesta")
    guest = make()
    guest.paste.setPlainText(online.Invite("", password="ab", game="Pokémon X", tunnel=TUNNEL).code())
    guest.join_room()
    wait(lambda: guest.guide)
    assert guest.guide.why == "silent" and not calls["connect"] and not guest.busy


def test_bad_tunnel_is_refused():
    for bad in ("", "x@https://a.b/", "ab" * 32 + "@http://a.b/", "ab" * 32 + "@https://a.b/ --x"):
        code = online.Invite("", tunnel=bad or "-").code()
        assert online.parse_invite(code) is None


def test_question_fits(world):
    from pokedex.ui.connection_dialog import ConnectionDialog
    app = QtWidgets.QApplication.instance()
    for state in ("on", "off", "missing"):
        d = ConnectionDialog(state)
        d.show()
        for _ in range(3):
            app.processEvents()
        assert d.height() < 620
        for lab in d.findChildren(QtWidgets.QLabel):
            if lab.wordWrap():
                assert lab.height() >= lab.heightForWidth(lab.width()), lab.text()
        d.close()


def test_every_guide_fits(world):
    from pokedex import online_guide
    from pokedex.ui.online_guide import OnlineGuideDialog
    app = QtWidgets.QApplication.instance()
    c = online_guide.Context(24872, "192.168.1.50", "192.168.1.1", {"ip": "192.168.1.9", "port": 1},
                             "85.10.", firewall=False)
    for why in ("no_router", "refused", "cgnat", "double", "offline", "no_ip", "moved", "silent",
                "needs_radmin", "friend_cant", "no_auto", "no_auto_guest", "no_bridge", "otra"):
        d = OnlineGuideDialog(why, c)
        d.show()
        for i in range(len(d.guide.steps)):
            d._go(i)
            for _ in range(3):
                app.processEvents()
            assert d.step.button and d.height() < 760, (why, i, d.height())
            for lab in d.findChildren(QtWidgets.QLabel):
                if lab.isVisible() and lab.wordWrap():
                    assert lab.height() >= lab.heightForWidth(lab.width()), (why, i, lab.text())
        d.close()


def test_closing_the_launcher_closes_the_port(world):
    make, wait, calls, _tmp, _mod = world
    host = make()
    host.start_room()
    wait(lambda: host.room is not None)
    host.shutdown()
    assert calls["closed"] == [MAP] and host.config.data["online_puerto"] == {}


def test_password_in_sight_when_azahar_needs_help(world, bridge, monkeypatch):
    """Si no se puede escribir en Azahar, la contraseña se ve, se copia y se puede volver a probar."""
    make, wait, calls, _tmp, mod = world
    results = ["dialog", "ok"]
    monkeypatch.setattr(mod.netsetup, "auto_connect",
                        lambda pid, ip, port, password="": calls["connect"].append(password) or results.pop(0))
    monkeypatch.setattr(mod.upnp, "room_answers", lambda *a: True)
    names = []
    monkeypatch.setattr(mod.netsetup, "prepare_azahar", lambda c, ip, port, host="": names.append(host) or
                        {"name": True, "name_value": mod.netsetup.other_name("JUGADOR", host)})
    guest = make()
    guest.paste.setPlainText(online.Invite("", password="c4fe12", game="Pokémon X", host="jugador",
                                           tunnel=TUNNEL).code())
    guest.join_room()
    wait(lambda: "c4fe12" in guest.join_info.text.text())
    guest.join_info.text.linkActivated.emit("copy")
    assert QtWidgets.QApplication.clipboard().text() == "c4fe12"
    guest.join_info.text.linkActivated.emit("again")
    wait(lambda: guest.joined)
    said = guest.join_info.text.text()
    assert calls["connect"] == ["c4fe12"] * 2 and names == ["jugador"]
    assert "JUGADOR2" in said and "c4fe12" not in said


def test_same_name_as_the_host():
    from pokedex.netsetup import NAME_RE, other_name
    assert other_name("Daniela", "Marta") == "Daniela" and other_name("Daniela", "") == "Daniela"
    for name in ("Pepe", "Entrenador"):
        new = other_name(name, name.lower())
        assert new != name and NAME_RE.match(new)


def _windows(monkeypatch, focus, script):
    """Azahar de mentira: ventanas y foco, con el reloj corriendo solo."""
    from pokedex import netsetup as n
    clock = [0.0]
    monkeypatch.setattr(n.time, "time", lambda: clock[0])
    monkeypatch.setattr(n.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    wins, sent = {1: "Azahar 2126.2 | Sol", 9: "Azahar"}, []
    monkeypatch.setattr(n, "_windows_of", lambda pid: list(reversed(wins.items())))
    monkeypatch.setattr(n, "_focus", lambda h: focus(h, clock[0]))
    monkeypatch.setattr(n, "_send_keys", lambda k: wins.__setitem__(2, "Conexión directa"))
    monkeypatch.setattr(n, "_send_sequence", lambda k: sent.append(k) or script(wins, len(sent)))
    return n, wins, sent


def test_auto_connect_keeps_trying(monkeypatch):
    # Otra ventana tiene el foco 20 s y la primera vez las teclas se pierden
    n, _w, sent = _windows(monkeypatch, lambda h, t: t > 20 and h != 9,
                           lambda wins, times: times == 2 and wins.pop(2))
    assert n._auto_connect(5, "127.0.0.1", 24872, "ab", 60) == "ok" and len(sent) == 2


def test_auto_connect_gives_up_in_time(monkeypatch):
    n, _w, sent = _windows(monkeypatch, lambda h, t: False, lambda *a: None)
    assert n._auto_connect(5, "127.0.0.1", 24872, "ab", 45) == "manual" and not sent and n.time.time() < 60
    n, _w, _s = _windows(monkeypatch, lambda h, t: h == 1, lambda *a: None)
    assert n._auto_connect(5, "127.0.0.1", 24872, "ab", 45) == "dialog"


def test_auto_connect_slow_pc_and_lost_keys(monkeypatch):
    """El diálogo ya estaba abierto (salió tarde) y la primera vez se pierde la contraseña."""
    def script(wins, times):
        if times == 1:
            wins[3] = "Error"
        else:
            wins.pop(2)
    n, wins, sent = _windows(monkeypatch, lambda h, t: True, script)
    wins[2] = "Conexión Directa"
    monkeypatch.setattr(n, "_send_keys", lambda k: wins.pop(3) if k == [n.VK_RETURN] else pytest.fail("ya está"))
    assert n._auto_connect(5, "127.0.0.1", 24872, "ab", 45) == "ok" and len(sent) == 2
    n, wins, sent = _windows(monkeypatch, lambda h, t: True, lambda w, times: w.__setitem__(3, "Error"))
    wins[2] = "Conexión Directa"
    monkeypatch.setattr(n, "_send_keys", lambda k: wins.pop(3))
    assert n._auto_connect(5, "127.0.0.1", 24872, "ab", 45) == "error" and len(sent) == 2
