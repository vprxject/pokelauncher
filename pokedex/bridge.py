"""Conexión automática del online de 3DS: une los dos PCs sin abrir puertos ni instalar nada.

Lo hace pokedex/puente/pokepuente (código en tools/pokepuente, usa iroh). Va directo entre los dos PCs
si se puede y, si no, por un servidor gratuito de iroh, que ve las IPs pero no el contenido (va cifrado).
El programa vive lo que dura la sala: se cierra con ella y también si muere el launcher.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from . import logs, procs

EXE = Path(__file__).with_name("puente") / ("pokepuente.exe" if sys.platform == "win32" else "pokepuente")
WAIT = 45000            # más que lo que tarda el programa en rendirse solo


class Bridge(QObject):
    """`ready` da «id@servidor» a quien crea la sala, o el puerto de este PC a quien se une.

    `failed(causa)` si no llega a estar listo: "sin_repetidor", "no_contesta" o "no_arranca".
    `lost()` si se corta después."""
    ready = Signal(object)
    failed = Signal(str)
    lost = Signal()

    def __init__(self, args: list[str], parent=None):
        super().__init__(parent)
        self.args = args
        self.is_ready = self.over = False
        self.why = "no_arranca"
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(lambda *_: self._end())
        self.proc.errorOccurred.connect(self._error)
        self.timer = QTimer(self, singleShot=True, interval=WAIT, timeout=self._end)

    @classmethod
    def host(cls, port: int, parent=None) -> "Bridge":
        return cls(["sala", str(port)], parent)

    @classmethod
    def guest(cls, tunnel: str, port: int, parent=None) -> "Bridge":
        node, _, relay = tunnel.partition("@")
        return cls(["entrar", node, relay, str(port)], parent)

    def start(self):
        self.timer.start()
        self.proc.start(str(EXE), self.args)

    def _error(self, error):
        if error == QProcess.FailedToStart:          # falta el archivo o lo ha quitado el antivirus
            self._end()

    def _read(self):
        while self.proc.canReadLine() and not self.over:
            words = bytes(self.proc.readLine()).decode("utf-8", "replace").split()
            if not words:
                continue
            if words[0] == "LISTO" and len(words) == 3:
                self._ready(f"{words[1]}@{words[2]}")
            elif words[0] == "PUERTO" and len(words) == 2:
                self._ready(int(words[1]))
            elif words[0] == "ERROR":
                self.why = words[1] if len(words) > 1 else self.why
            elif words[0] == "CAMINO":
                logs.log.info("Online: conexión automática, camino %s", words[1])

    def _ready(self, what):
        self.is_ready = True
        self.timer.stop()
        procs.adopt(self.proc.processId())
        self.ready.emit(what)

    def _end(self):
        if self.over:
            return
        self._read()
        if self.over:                                # lo ha parado quien escuchaba
            return
        self.over = True
        self.timer.stop()
        self._kill()
        logs.log.info("Online: conexión automática terminada (%s)", "cortada" if self.is_ready else self.why)
        if self.is_ready:
            self.lost.emit()
        else:
            self.failed.emit(self.why)

    def _kill(self):
        if self.proc.state() != QProcess.NotRunning:
            self.proc.closeWriteChannel()            # al cerrarse la entrada, se cierra solo
            if not self.proc.waitForFinished(1500):
                self.proc.kill()
                self.proc.waitForFinished(1000)

    def stop(self):
        """Lo cierra sin avisar a nadie."""
        self.over = True
        self.timer.stop()
        self._kill()
        self.deleteLater()
