"""El equipo de un juego de 3DS dentro de Azahar, mientras juegas. Solo lectura.

No se usan direcciones apuntadas a mano, que cambian con cada juego y versión. Se busca: la
partida guardada dice qué Pokémon hay, y cada uno empieza por un número suyo (`ref`) que está
tal cual en la memoria. Donde aparezca hay que comprobar que sea un equipo de verdad (suma de
control, nivel y PS que cuadren) y, a partir de ahí, basta con releer esos pocos bytes.

El juego puede tener el equipo en varios sitios (el de siempre, la copia de la partida, el del
combate). Manda el último que haya cambiado.
"""
from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field

from . import pkm67
from .pkm67 import BOX_SLOTS, STATS, STORED, Layout, Mon, Snapshot

RAM = 128 << 20                 # la memoria de la consola es el único bloque así de grande
CHUNK = 4 << 20
STRIDES = {232: 260, 344: 484}  # dónde van los PS -> cuánto hay de un Pokémon al siguiente
MISSES = 20
SCAN_LOST, SCAN_FOUND = 4.0, 30.0       # s hasta la siguiente búsqueda
BOX_EVERY = 4                   # las cajas ocupan más: se miran una de cada tantas veces


@dataclass
class Table:
    """Un sitio donde está el equipo."""
    at: int
    stride: int
    stats: int
    raw: bytes = b""
    party: list[Mon] = field(default_factory=list)
    changed: float = 0.0
    misses: int = 0

    @property
    def size(self) -> int:
        return 5 * self.stride + self.stats + STATS


def _slot(raw: bytes) -> bool:
    """¿Es un hueco de una caja? Vacío (sin clave) o con un Pokémon que cuadra."""
    return not any(raw[:4]) or pkm67.open_stored(raw) is not None


class LiveParty:
    def __init__(self, memory, layout: Layout, gyms: list[dict], spot=None, clock=time.monotonic):
        self.mem, self.lay, self.gyms = memory, layout, gyms
        self.spot = spot                         # [distancia al principio, salto, PS] de otra vez
        self.clock = clock
        self.refs: set[str] = set()              # a quién buscar
        self.known: set[str] = set()             # Pokémon de esta partida
        self.save = b""
        self.base = 0
        self.tables: dict[int, Table] = {}
        self.progress: dict[int, tuple[bytes, float]] = {}      # dirección -> (bytes, cambio)
        self.boxes: dict[int, bytes] = {}        # dirección -> las cajas enteras
        self.boxed: dict[str, Mon] = {}          # los que han ido a las cajas desde que guardaste
        self._turn = 0
        self.log: list[str] = []
        self._best = self._odd = 0

    def know(self, snap: Snapshot, save: bytes = b""):
        """Lo último que se sabe de la partida: a quién hay que buscar."""
        self.refs = {m.ref for m in snap.party}
        self.known |= self.refs | {m.ref for m in snap.boxes or []}
        self.save = save or self.save
        self.boxed = {r: m for r, m in self.boxed.items() if r not in self.known}

    # --- buscar
    def _region(self) -> tuple[int, int] | None:
        big = self.mem.regions(RAM)
        return max(big, key=lambda r: r[1]) if big else None

    @property
    def direct(self) -> bool:
        return True

    def scan(self, pause=lambda: None) -> float:
        """Busca y dice cuánto esperar para volver a hacerlo."""
        return SCAN_FOUND if self.search(pause) else SCAN_LOST

    def search(self, pause=lambda: None) -> bool:
        """Recorre la memoria de la consola. `pause` se llama entre trozo y trozo."""
        region = self._region()
        if region is None:
            return False
        self.base, size = region
        if self.spot and not self.tables:
            off, stride, stats = self.spot
            self._add(Table(self.base + off, stride, stats))
        heads = {bytes.fromhex(r)[::-1] for r in self.refs}
        block, inside = self._landmark()
        slot, before = self._box_landmark()
        if not heads and not block and not slot:
            return bool(self.tables)
        hits, marks, stored = [], [], []
        for off, data in self.mem.chunks(self.base, size, CHUNK, 64):
            for want, out in [(h, hits) for h in heads] + [
                    x for x in ((block, marks), (slot, stored)) if x[0]]:
                i = data.find(want)
                while 0 <= i < CHUNK:
                    out.append(self.base + off + i)
                    i = data.find(want, i + 1)
            pause()
        for at in hits:
            if not any(t.at <= at < t.at + t.size for t in self.tables.values()):
                self._try(at, hits)
        if hits and not self.tables and len(hits) != self._odd:
            # Está en la memoria pero no como se espera: sin esto en el registro no se arregla
            self._odd = len(hits)
            self.log.append(f"{len(hits)} apariciones y ningún equipo: " + ", ".join(
                f"+{h - self.base:#x}{'' if pkm67.open_stored(self.mem.read(h, STORED)) else ' (otra forma)'}"
                for h in hits[:8]))
        for at in marks:
            self._watch(at + inside)
        for at in stored:
            self._watch_boxes(at - before)
        return bool(self.tables)

    def _try(self, at: int, hits: list[int]):
        """¿Es de un equipo? Si lo es, busca dónde empieza y cuánto salta."""
        raw = self.mem.read(at, STORED + 256)
        m = pkm67.mon(raw, gen=self.lay.gen)
        if m is None:
            return
        key = int(m.ref, 16)
        stats = next((o for o in range(STORED, STORED + 256 - STATS, 4)
                      if pkm67.open_stats(raw[o:o + STATS], key, m.level)), None)
        if stats is None:
            return                                          # está en una caja
        stride = STRIDES.get(stats) or min(
            (abs(h - at) for h in hits if stats < abs(h - at) < 0x800), default=stats + 0x1C)
        first = at
        for _ in range(5):
            if pkm67.mon(self.mem.read(first - stride, STORED), gen=self.lay.gen) is None:
                break
            first -= stride
        self._add(Table(first, stride, stats))

    def _add(self, t: Table):
        if t.at in self.tables:
            return
        raw = self.mem.read(t.at, t.size)
        party = self._party(raw, t)
        if party and (not self.known or self.known & {m.ref for m in party}):
            t.raw, t.party = raw, party
            self.tables[t.at] = t
            self.log.append(f"equipo en +{t.at - self.base:#x}, cada {t.stride}, PS en {t.stats}, "
                            f"son {len(party)}")

    def _party(self, raw: bytes, t: Table) -> list[Mon] | None:
        """Los Pokémon de la tabla, o None si no está entera (se pilló a medio escribir)."""
        out: list[Mon] = []
        for i in range(6):
            one = raw[i * t.stride:i * t.stride + t.stats + STATS]
            if len(one) < STORED or struct.unpack_from("<I", one)[0] == 0:
                break
            m = pkm67.mon(one[:STORED], one[t.stats:], self.lay.gen)
            if m is None or m.hp is None:
                return None
            if any(x.ref == m.ref for x in out):
                break
            out.append(m)
        return out or None

    # --- medallas y cristales
    def _landmark(self) -> tuple[bytes, int]:
        """Un trozo de la partida fácil de reconocer cerca del dato, y a qué distancia está."""
        if not self.save or self.progress:
            return b"", 0
        if self.lay.badges:
            start = self.lay.badges - 4                     # el dinero y, detrás, las medallas
            return self.save[start:start + 16], 4
        near = range(self.lay.crystals - 32, max(self.lay.crystals - 0xC00, 0), -32)
        for start in (self.lay.crystals, *near):            # la mochila va seguida
            piece = self.save[start:start + 32]
            if sum(b != 0 for b in piece) >= 10:
                return piece, self.lay.crystals - start
        return b"", 0

    def _facts_size(self) -> int:
        return 1 if self.lay.badges else 4 * self.lay.crystal_slots

    def _watch(self, at: int):
        start = self.lay.badges or self.lay.crystals
        size = self._facts_size()
        raw = self.mem.read(at, size)
        if raw == self.save[start:start + size]:            # tiene que ser igual que lo guardado
            self.progress[at] = (raw, 0.0)
            self.log.append(f"progreso en +{at - self.base:#x}")

    def _done(self) -> dict[int, bool] | None:
        size = self._facts_size()
        for at, (old, _) in list(self.progress.items()):
            raw = self.mem.read(at, size)
            if raw != old:
                if not self._sane(raw):
                    del self.progress[at]                   # ese sitio ya se usa para otra cosa
                    continue
                self.progress[at] = (raw, self.clock())
        if not self.progress:
            return None
        raw, when = max(self.progress.values(), key=lambda x: x[1])
        if not when:
            return None                                     # sin novedades desde que guardaste
        image = bytearray(self.save)
        start = self.lay.badges or self.lay.crystals
        image[start:start + size] = raw
        return pkm67.progress(bytes(image), self.lay, self.gyms)

    def _sane(self, raw: bytes) -> bool:
        if self.lay.badges:
            return True
        ids = [x & 0x3FF for x in struct.unpack(f"<{len(raw) // 4}I", raw) if x]
        return bool(ids) and all(776 <= i <= 1000 for i in ids)

    # --- las cajas
    def _box_landmark(self) -> tuple[bytes, int]:
        """El primer Pokémon guardado en una caja y a qué distancia está del principio."""
        if not self.save or self.boxes:
            return b"", 0
        for off in range(0, self.lay.boxes * BOX_SLOTS * STORED, STORED):
            raw = self.save[self.lay.box + off:self.lay.box + off + STORED]
            if any(raw[8:]) and pkm67.mon(raw, gen=self.lay.gen):
                return raw, off
        return b"", 0

    def _watch_boxes(self, at: int):
        raw = self.mem.read(at, self.lay.boxes * BOX_SLOTS * STORED)
        if raw and all(_slot(raw[i:i + STORED]) for i in range(0, BOX_SLOTS * STORED, STORED)):
            self.boxes[at] = raw
            self._new_in(raw, self.save[self.lay.box:self.lay.box + len(raw)])
            self.log.append(f"cajas en +{at - self.base:#x}")

    def _new_in(self, raw: bytes, old: bytes) -> bool:
        """Apunta quién hay nuevo. Devuelve False si algún hueco no tiene sentido."""
        for i in range(0, len(raw), STORED):
            one = raw[i:i + STORED]
            if one != old[i:i + STORED]:
                if not _slot(one):
                    return False
                m = pkm67.mon(one, gen=self.lay.gen)
                if m and m.ref not in self.known:
                    self.boxed[m.ref] = m
        return True

    def _look_in_boxes(self):
        self._turn += 1
        if self._turn % BOX_EVERY:
            return
        for at, old in list(self.boxes.items()):
            raw = self.mem.read(at, len(old))
            if raw == old:
                continue
            if raw and self._new_in(raw, old):
                self.boxes[at] = raw
            else:
                del self.boxes[at]                  # a medio escribir o ya es otra cosa: se rebusca

    # --- leer
    def read(self) -> Snapshot | None:
        """Cómo está el equipo ahora mismo; None si no se sabe."""
        for t in list(self.tables.values()):
            raw = self.mem.read(t.at, t.size)
            if raw == t.raw:
                t.misses = 0
                continue
            party = self._party(raw, t)
            if party is None or not self.known & {m.ref for m in party}:
                t.misses += 1
                if t.misses >= MISSES:
                    del self.tables[t.at]
                    self.log.append(f"el equipo ya no está en +{t.at - self.base:#x}")
                continue
            t.misses, t.raw = 0, raw
            if party != t.party:
                t.party, t.changed = party, self.clock()
        if not self.tables:
            return None
        best = max(self.tables.values(), key=lambda t: (t.changed, t.stride == 484))
        if best.at != self._best:
            self._best = best.at
            self.log.append(f"manda el de +{best.at - self.base:#x}")
        self.refs = {m.ref for m in best.party}
        self.known |= self.refs
        if best.changed:
            self.spot = [best.at - self.base, best.stride, best.stats]
        self._look_in_boxes()
        return Snapshot(best.party, boxes=list(self.boxed.values()) or None, done=self._done())
