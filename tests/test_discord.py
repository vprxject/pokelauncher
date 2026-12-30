"""«Jugando a… con PokeLauncher»: un Discord de mentira al otro lado del canal local."""
import json
import struct
import sys
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("PySide6.QtNetwork")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402

from pokedex import discord  # noqa: E402
from pokedex.catalog import BY_KEY  # noqa: E402
import test_close_game as closing  # noqa: E402

GOOD, play, until = closing.GOOD, closing.play, closing.until
app, window = closing.app, closing.window

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="el canal de mentira es de Linux")

X = NS(id="x", platform="3ds", entry=BY_KEY["x"], title="Pokémon X")
RED = NS(id="r", platform="gb", entry=BY_KEY["red"], title="Pokémon Edición Roja")


class FakeDiscord:
    """`mode`: normal, viejo (no admite `name`), error, desconocida (rechaza la aplicación) o mudo."""

    def __init__(self, n=0, mode="normal"):
        self.mode, self.got, self.shown, self.socks = mode, [], None, []
        self.server = QLocalServer()
        assert self.server.listen(discord._pipe(n)), self.server.errorString()
        self.server.newConnection.connect(self._new)

    def _new(self):
        s = self.server.nextPendingConnection()
        self.socks.append(s)
        s.readyRead.connect(lambda: self._read(s))
        s.disconnected.connect(lambda: setattr(self, "shown", None))

    def send(self, op, data):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        packet = struct.pack("<II", op, len(raw)) + raw
        self.socks[-1].write(packet[:5])               # a trozos, como puede llegar de verdad
        self.socks[-1].flush()
        self.socks[-1].write(packet[5:])

    def _read(self, s):
        buf = bytes(s.readAll())
        while buf:
            op, size = struct.unpack("<II", buf[:8])
            data, buf = json.loads(buf[8:8 + size]), buf[8 + size:]
            self.got.append((op, data))
            if op == discord.HANDSHAKE and self.mode == "desconocida":
                self.send(discord.CLOSE, {"code": 4000, "message": "Invalid Client ID"})
            elif op == discord.HANDSHAKE and self.mode != "mudo":
                self.send(discord.FRAME, {"cmd": "DISPATCH", "evt": "READY",
                                          "data": {"user": {"username": "secreto"}}})
            elif op == discord.FRAME:
                self._activity(data)

    def _activity(self, data):
        act = data["args"].get("activity")
        if self.mode == "error" and "name" in (act or {}):
            self.send(discord.FRAME, {"cmd": "SET_ACTIVITY", "evt": "ERROR", "nonce": data["nonce"],
                                      "data": {"code": 4000, "message": "no"}})
            return
        self.shown = act and {**act, "pid": data["args"]["pid"]}
        name = "PokeLauncher" if self.mode == "viejo" else (act or {}).get("name", "PokeLauncher")
        self.send(discord.FRAME, {"cmd": "SET_ACTIVITY", "nonce": data["nonce"],
                                  "data": act and {**act, "name": name}})

    def close(self):
        self.server.close()
        for s in self.socks:
            s.abort()


@pytest.fixture(autouse=True)
def setup(app, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(discord, "APP_ID", "123")
    monkeypatch.setattr(discord, "RETRY_MS", 100)
    monkeypatch.setattr(discord, "REPLY_MS", 200)


@pytest.fixture
def make():
    made = []

    def new(cls, *a, **k):
        made.append(cls(*a, **k))
        return made[-1]
    yield new
    for x in reversed(made):
        x.close() if isinstance(x, FakeDiscord) else x._reset()


def spin(app, ms=400):  # noqa: F811
    from PySide6.QtTest import QTest
    QTest.qWait(ms)


def test_shows_and_clears(app, make):  # noqa: F811
    d, p = make(FakeDiscord), make(discord.DiscordPresence)
    p.started(X, 42)
    until(app, lambda: d.shown)
    assert d.got[0] == (discord.HANDSHAKE, {"v": 1, "client_id": "123"})
    assert d.shown["name"] == "Pokémon X con PokeLauncher" and d.shown["details"] == "Nintendo 3DS"
    assert d.shown["pid"] == 42 and d.shown["type"] == 0 and d.shown["timestamps"]["start"] > 1e9
    p.started(RED, 42)
    until(app, lambda: d.shown["details"] == "Game Boy")
    p.finished("r")                                    # vuelve al que sigue abierto
    until(app, lambda: d.shown["details"] == "Nintendo 3DS")
    p.finished("x")
    until(app, lambda: d.shown is None)
    assert "activity" not in d.got[-1][1]["args"]
    until(app, lambda: p.sock.state() == QLocalSocket.UnconnectedState)
    p.started(X, 42)                                   # y otra vez
    until(app, lambda: d.shown)


@pytest.mark.parametrize("mode", ["viejo", "error"])
def test_discord_without_custom_name(app, make, mode):  # noqa: F811
    d, p = make(FakeDiscord, mode=mode), make(discord.DiscordPresence)
    p.started(X, 42)
    until(app, lambda: d.shown and "name" not in d.shown)
    assert d.shown["details"] == "Pokémon X con PokeLauncher"
    spin(app)
    assert len(d.got) == 3                             # saludo y dos intentos: no entra en bucle


def test_switch_in_settings(app, make):  # noqa: F811
    d, p = make(FakeDiscord), make(discord.DiscordPresence, False)
    p.started(X, 42)
    spin(app)
    assert not d.socks                                 # apagado: ni se conecta
    p.set_enabled(True)
    until(app, lambda: d.shown)
    p.set_enabled(False)
    until(app, lambda: d.shown is None)
    spin(app)
    assert len(d.socks) == 1


def test_discord_opened_later_and_restarted(app, make):  # noqa: F811
    p = make(discord.DiscordPresence)
    p.started(X, 42)
    spin(app, 250)
    d = make(FakeDiscord)
    until(app, lambda: d.shown)
    start = d.shown["timestamps"]["start"]
    d.close()
    spin(app, 250)
    d2 = make(FakeDiscord)
    until(app, lambda: d2.shown)
    assert d2.shown["timestamps"]["start"] == start    # el tiempo de juego no vuelve a cero


def test_deaf_pipe_and_garbage(app, make):  # noqa: F811
    deaf, d, p = make(FakeDiscord, 0, "mudo"), make(FakeDiscord, 3), make(discord.DiscordPresence)
    p.started(X, 42)
    until(app, lambda: d.shown)
    assert deaf.got
    d.send(discord.PING, {"a": 1})
    until(app, lambda: d.got[-1] == (discord.PONG, {"a": 1}))
    for junk in (b"{roto", b"[]", b"\xff\xff"):
        n = len(d.socks)
        d.send(discord.FRAME, junk)
        until(app, lambda: len(d.socks) > n and d.shown)


def test_unknown_app_gives_up_and_logs_nothing_private(app, make, caplog):  # noqa: F811
    d, p = make(FakeDiscord, mode="desconocida"), make(discord.DiscordPresence)
    p.started(X, 42)
    until(app, lambda: p._rejected)
    spin(app)
    assert len(d.socks) == 1 and "secreto" not in caplog.text


def test_without_app_id(app, make, monkeypatch):  # noqa: F811
    monkeypatch.setattr(discord, "APP_ID", "")
    d, p = make(FakeDiscord), make(discord.DiscordPresence)
    p.started(X, 42)
    spin(app)
    assert not d.socks


def test_file_names_stay_private():
    g = NS(id="h", platform="gba", entry=None, title="Hack de Pepe Garcia")
    assert discord.describe(g) == ("Un juego de Game Boy Advance con PokeLauncher", "Game Boy Advance")


def test_from_the_launcher(app, window, tmp_path, make):  # noqa: F811
    """Con el juego de verdad: sale al abrirlo, se quita y se pone en Ajustes, y se va al cerrarlo."""
    from pokedex.ui.dialogs import SettingsDialog
    d = make(FakeDiscord)
    g = play(app, window, tmp_path, GOOD)
    until(app, lambda: d.shown)
    assert d.shown["name"] == "Pokémon Edición Rojo Fuego con PokeLauncher"
    assert d.shown["pid"] == window.running[g.id].processId()
    for on in (False, True):
        dlg = SettingsDialog(window.config, window, games=window.games, tool_dirs=[])
        assert dlg.discord.isChecked() is not on
        dlg.discord.setChecked(on)
        dlg.accept()
        window.discord.set_enabled(window.config["discord"])
        until(app, lambda: bool(d.shown) is on)
        assert json.loads(window.config.path.read_text(encoding="utf-8"))["discord"] is on
    window.running[g.id].terminate()
    until(app, lambda: not window.running and d.shown is None)


def test_emulators_own_notice_is_off(tmp_path):
    from pokedex import graphics, switch
    from pokedex.config import Config
    cfg = Config(tmp_path / "c.json")
    cfg["azahar_user_dir"] = str(tmp_path / "az")
    ini = tmp_path / "az" / "config" / "qt-config.ini"
    ini.parent.mkdir(parents=True)
    ini.write_text("[UI]\nenable_discord_presence\\default=true\nenable_discord_presence=true\ntheme=x\n")
    graphics.apply_azahar(cfg)
    text = ini.read_text()
    assert "enable_discord_presence=false" in text and "enable_discord_presence=true" not in text
    assert "enable_discord_presence\\default=false" in text and "theme=x" in text

    exe = tmp_path / "Ryujinx" / "Ryujinx.exe"
    own = exe.parent / "portable" / "games" / "0100abf008968000" / "Config.json"
    own.parent.mkdir(parents=True)
    general = exe.parent / "portable" / "Config.json"
    for f in (own, general):
        f.write_text(json.dumps({"enable_discord_integration": True, "res_scale": 3}))
    switch.no_own_discord(exe, "0100ABF008968000")
    for f in (own, general):
        assert json.loads(f.read_text()) == {"enable_discord_integration": False, "res_scale": 3}
