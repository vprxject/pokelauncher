"""«Jugando Pokémon X con PokeLauncher» en Discord (Rich Presence).

Se habla con el Discord de este PC por su canal local (la tubería «discord-ipc-N»), sin internet, sin
cuenta y sin permisos. Si se ve o no, y quién lo ve, lo decide cada uno en Discord. Todo va sin
esperar: con Discord cerrado, colgado o sin instalar, el juego ni se entera.

Protocolo: https://docs.discord.com/developers/topics/rpc. Cada mensaje son 8 bytes (tipo y tamaño,
little-endian) y un JSON.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import time
import uuid

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalSocket

from . import logs
from .catalog import PLATFORMS

APP_ID = "1587510557379002480"     # la aplicación PokeLauncher en Discord (es público). Vacío: apagado
LOGO = "logo"                      # imagen subida en Rich Presence › Art Assets
PIPES = 10                         # Discord usa la primera libre de 0 a 9
RETRY_MS = 15_000                  # por si abres Discord con el juego ya en marcha
REPLY_MS = 5_000                   # si una tubería no contesta, se prueba la siguiente
MAX_REPLY = 1 << 20
HANDSHAKE, FRAME, CLOSE, PING, PONG = range(5)
BAD_APP_ID = 4000


def _pipe(n: int) -> str:
    if sys.platform == "win32":
        return f"discord-ipc-{n}"
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", f"discord-ipc-{n}")


def _ready(n: int) -> bool:
    """En Windows, conectar a una tubería ocupada pararía la ventana unos segundos: se mira antes."""
    if sys.platform != "win32":
        return True
    import ctypes
    return bool(ctypes.windll.kernel32.WaitNamedPipeW(f"\\\\.\\pipe\\{_pipe(n)}", 1))


def describe(game) -> tuple[str, str]:
    """(texto, consola). Si el juego no está en el catálogo su título es el nombre del archivo: no sale."""
    console = PLATFORMS[game.platform]["name"]
    title = game.entry.title if game.entry else f"Un juego de {console}"
    return f"{title} con PokeLauncher", console


class DiscordPresence(QObject):
    def __init__(self, enabled: bool = True, parent=None):
        super().__init__(parent)
        self.enabled = enabled
        self.playing: dict[str, dict] = {}     # juegos abiertos; se enseña el último
        self._rejected = False                 # Discord no conoce la aplicación: no insistir
        self._told = False
        self._pipe_n = 0
        self._linked = False                   # Discord ha contestado al saludo
        self._buffer = b""
        self._sent = ""                        # texto pedido, hasta que Discord conteste
        self.sock = QLocalSocket(self)
        self.sock.connected.connect(self._hello)
        self.sock.readyRead.connect(self._read)
        self.sock.disconnected.connect(self._lost)
        self.sock.errorOccurred.connect(self._error)
        self.retry = QTimer(self, singleShot=True, interval=RETRY_MS)
        self.retry.timeout.connect(self._connect)
        self.reply = QTimer(self, singleShot=True, interval=REPLY_MS)
        self.reply.timeout.connect(self._next)

    # --- lo que usa el launcher
    def started(self, game, pid: int):
        text, console = describe(game)
        self.playing[game.id] = {"text": text, "console": console, "pid": int(pid),
                                 "start": int(time.time())}
        self._update()

    def finished(self, game_id: str):
        if self.playing.pop(game_id, None):
            self._update()

    def set_enabled(self, on: bool):
        if on != self.enabled:
            self.enabled = on
            self._update()

    # --- conexión
    def _wanted(self) -> dict | None:
        if not (self.enabled and APP_ID and self.playing) or self._rejected:
            return None
        return list(self.playing.values())[-1]

    def _update(self):
        if not self._wanted():
            self._hang_up()
        elif self._linked:
            self._show()
        elif self.sock.state() == QLocalSocket.UnconnectedState:
            self._connect()

    def _connect(self):
        self.retry.stop()
        self._pipe_n = -1
        self._next()

    def _next(self):
        """Prueba la siguiente tubería; si no queda ninguna, se vuelve a mirar en un rato."""
        self._reset()
        if not self._wanted():
            return
        for n in range(self._pipe_n + 1, PIPES):
            if _ready(n):
                self._pipe_n = n
                self.reply.start()
                # En el siguiente turno: aquí se llega también desde un aviso del propio socket
                QTimer.singleShot(0, self, self._open)
                return
        if not self._told:                     # una vez, no cada 15 segundos
            self._told = True
            logs.log.info("Discord: no contesta. Se vuelve a mirar cada poco")
        self.retry.start()

    def _open(self):
        if self._wanted() and self.sock.state() == QLocalSocket.UnconnectedState:
            self.sock.connectToServer(_pipe(self._pipe_n))

    def _reset(self):
        self.reply.stop()
        self._linked, self._buffer, self._sent = False, b"", ""
        self.sock.blockSignals(True)
        self.sock.abort()
        self.sock.blockSignals(False)

    def _hang_up(self):
        self.retry.stop()
        if self._linked:
            self._command(self._pid, None)
            self.sock.flush()
            self.sock.waitForBytesWritten(200)
        self._reset()

    def _error(self, _err):
        if not self._linked:
            self._next()

    def _lost(self):
        """Se ha cerrado Discord."""
        self._reset()
        if self._wanted():
            self.retry.start()

    # --- mensajes
    def _send(self, op: int, data: dict):
        raw = json.dumps(data).encode()
        self.sock.write(struct.pack("<II", op, len(raw)) + raw)

    def _hello(self):
        self._send(HANDSHAKE, {"v": 1, "client_id": APP_ID})

    def _command(self, pid: int, activity: dict | None):
        args = {"pid": pid}
        if activity:
            args["activity"] = activity
        self._send(FRAME, {"cmd": "SET_ACTIVITY", "args": args, "nonce": str(uuid.uuid4())})

    def _show(self, plain: bool = False):
        """Con `name`, Discord dice «Jugando a <texto>». Si no lo admite (`plain`), diría «Jugando a
        PokeLauncher» y el texto va debajo."""
        g = self._wanted()
        self._pid = g["pid"]
        activity = {"type": 0, "timestamps": {"start": g["start"]},
                    "assets": {"large_image": LOGO, "large_text": "PokeLauncher"}}
        if plain:
            activity.update(details=g["text"], state=g["console"])
        else:
            activity.update(name=g["text"], details=g["console"])
        self._sent = "" if plain else g["text"]
        self._command(g["pid"], activity)

    def _read(self):
        self._buffer += bytes(self.sock.readAll())
        while len(self._buffer) >= 8:
            op, size = struct.unpack("<II", self._buffer[:8])
            if size > MAX_REPLY:
                self._next()                       # eso no es Discord
                return
            if len(self._buffer) < 8 + size:
                return
            raw, self._buffer = self._buffer[8:8 + size], self._buffer[8 + size:]
            try:
                data = json.loads(raw or b"{}")
            except ValueError:
                data = None
            if not isinstance(data, dict):
                self._next()
                return
            self._handle(op, data)

    def _handle(self, op: int, data: dict):
        # Lo que manda Discord lleva datos de la cuenta: ni se guarda ni se apunta en el registro
        if op == PING:
            self._send(PONG, data)
        elif op == CLOSE:
            code = data.get("code")
            logs.log.warning("Discord ha cerrado la conexión (código %s)", code)
            self._rejected = code == BAD_APP_ID
            self._lost()
        elif op == FRAME and data.get("evt") == "READY":
            self.reply.stop()
            self._linked, self._told = True, False
            logs.log.info("Discord: conectado")
            if self._wanted():
                self._show()
        elif op == FRAME and data.get("cmd") == "SET_ACTIVITY":
            failed = data.get("evt") == "ERROR"
            answer = data.get("data") if isinstance(data.get("data"), dict) else {}
            if failed:
                logs.log.warning("Discord no ha aceptado la actividad (código %s)", answer.get("code"))
            elif answer:
                logs.log.info("Discord: actividad puesta («%s»)", answer.get("name"))
            wanted = self._wanted()
            # Las respuestas de un texto ya cambiado no cuentan
            if self._sent and wanted and wanted["text"] == self._sent \
                    and (failed or answer.get("name") != self._sent):
                logs.log.info("Discord no usa el texto como nombre: va debajo de «PokeLauncher»")
                self._show(plain=True)
