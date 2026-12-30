"""El lector automático: un hilo que mira la partida guardada y el juego abierto.

Avisa con un `Snapshot` cada vez que hay algo distinto. No toca nada: del archivo se lee una
copia en memoria y del emulador, solo los bytes que hacen falta. Si algo falla, se calla y el
panel sigue a mano.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from ..logs import LOG_DIR, log
from . import games, memory, pkm67, pkm89
from .live67 import LiveParty
from .live89 import LiveSwitch
from .pkm67 import Snapshot

TICK = 0.25                     # cada cuánto se mira el equipo
SAVE_EVERY = 1.0
PATIENCE = 12.0                 # s sin saber nada antes de decir que hace falta guardar
QUIET = 1.0                     # s que lleva sin cambiar el archivo antes de leerlo


def supported(key: str | None) -> bool:
    return (key or "") in pkm67.LAYOUTS or (key or "") in pkm89.GAMES


class SaveFile:
    """La partida guardada: lee una copia cada vez que cambia y se queda quieta."""

    def __init__(self, places: list[Path], key: str, clock=time.monotonic):
        self.places, self.key, self.clock = places, key, clock
        self._seen = self._read = None
        self._since = 0.0
        self.data: bytes | pkm89.Save = b""

    def find(self) -> Path | None:
        name = pkm89.GAMES[self.key].file if self.key in pkm89.GAMES else "main"
        found = [f for p in self.places if p.exists()
                 for f in ([p] if p.is_file() else p.rglob(name)) if f.is_file()]
        # Ryujinx tiene dos: la guardada («0») y la que el juego está escribiendo («1»)
        found = [f for f in found if f.parent.name == "0"] or found
        return max(found, key=lambda f: f.stat().st_mtime) if found else None

    def poll(self) -> Snapshot | None:
        try:
            path = self.find()
            if path is None:
                return None
            st = path.stat()
            mark = (path, st.st_mtime_ns, st.st_size)
            if mark == self._read:
                return None
            if mark != self._seen:
                first, self._seen, self._since = self._seen is None, mark, self.clock()
                if not first:
                    return None
            elif self.clock() - self._since < QUIET:
                return None
            data = path.read_bytes()
        except OSError:
            return None                              # el emulador la está escribiendo: otra vez será
        self._read = mark
        if self.key in pkm89.GAMES:
            snap, data = pkm89.read_save(data, self.key) or (None, data)
        else:
            snap = pkm67.read_save(data, self.key)
        if snap:
            self.data = data
        return snap


class Watcher(threading.Thread):
    """`tell(snapshot)` se llama desde este hilo: quien lo reciba tiene que pasarlo al de Qt.
    Con None avisa, una sola vez, de que aún no hay partida guardada ni se ve el equipo."""

    def __init__(self, key: str, pid: int, places: list[Path], tell, spot=None, refs=()):
        super().__init__(daemon=True, name="lector del panel")
        self.key, self.pid, self.tell, self.spot = key, pid, tell, spot
        self.refs = set(refs)                        # los que ya conoce la partida de locke
        self.save = SaveFile(places, key)
        self.live = False
        self.party: list[pkm67.Mon] = []             # el equipo de ahora mismo, si se ve entero
        self._stop_it = threading.Event()

    def stop(self):
        self._stop_it.set()

    def run(self):
        proc = None
        try:
            if memory.AVAILABLE:
                try:
                    proc = memory.Process(self.pid)
                except OSError as e:
                    log.warning("Panel: no se puede leer el emulador (%s). Solo al guardar.", e)
            self._loop(proc)
        except Exception:                            # noqa: BLE001 - el panel sigue a mano
            log.exception("Panel: el lector se ha parado")
        finally:
            self.party = []
            if proc:
                proc.close()

    @staticmethod
    def _keep(dump: bytes):
        """Los trozos de memoria del juego que explican un fallo. Se queda en este PC, junto al registro."""
        try:
            (LOG_DIR / "panel-memoria.bin.gz").write_bytes(dump)
            log.info("Panel: guardado panel-memoria.bin.gz (%d KB) para averiguar qué ha pasado", len(dump) >> 10)
        except OSError as e:
            log.info("Panel: no se ha podido guardar panel-memoria.bin.gz (%s)", e)

    def _party(self, proc) -> LiveParty | LiveSwitch | None:
        if not proc:
            return None
        if self.key in pkm89.GAMES:
            return LiveSwitch(proc, pkm89.GAMES[self.key], self.key, self.spot)
        return LiveParty(proc, pkm67.LAYOUTS[self.key], games.gyms(self.key), self.spot)

    def _loop(self, proc):
        party = self._party(proc)
        if party:
            party.refs, party.known = set(self.refs), set(self.refs)
        next_save = next_scan = 0.0
        last, waiting = None, time.monotonic() + PATIENCE
        while not self._stop_it.is_set():
            now = time.monotonic()
            if now >= next_save:
                next_save = now + SAVE_EVERY
                snap = self.save.poll()
                if snap:
                    log.info("Panel: partida leída (%d en el equipo, %d en las cajas)",
                             len(snap.party), len(snap.boxes or []))
                    if party:
                        party.know(snap, self.save.data)
                    now_live = party.read() if party else None
                    if now_live:                     # lo del juego abierto es más nuevo
                        snap.party, snap.done = now_live.party, now_live.done or snap.done
                    self.tell(snap)
                    last = waiting = None
            if party and (now >= next_scan or getattr(party, "hurry", False)):
                rest = party.scan(lambda: self._stop_it.wait(0.004))
                next_scan = time.monotonic() + rest
            snap = party.read() if party else None
            self.live = snap is not None and party.direct
            self.party = snap.party if self.live else []
            if snap and (snap.party, snap.done, snap.boxes) != last:
                last = (snap.party, snap.done, snap.boxes)
                self.spot, waiting = party.spot, None
                self.tell(snap)
            if waiting and now >= waiting:
                waiting = None
                self.tell(None)
            if party:
                for line in party.log:
                    log.info("Panel: %s", line)
                party.log.clear()
                if getattr(party, "dump", b""):
                    self._keep(party.dump)
                    party.dump = b""
                if not proc.alive():
                    return
            self._stop_it.wait(TICK)
