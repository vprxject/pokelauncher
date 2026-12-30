"""El equipo de un juego de Switch dentro de Ryujinx, mientras juegas. Solo lectura.

Ryujinx guarda la memoria del juego dos veces en su espacio de direcciones (la misma memoria,
vista desde dos sitios): por eso se la reconoce sin saber nada de su versión. Dentro se busca a
los Pokémon de la partida guardada, igual que en 3DS. Espada y Escudo los tienen siempre a la misma
distancia del principio: se mira ahí primero y, si no están, se busca.

La memoria de un juego de Switch es enorme. Se recorre a trozos cortos, entre lectura y lectura
del equipo, y solo las partes que el juego usa de verdad.

El equipo seguido que se encuentra así es muchas veces el de la partida guardada: solo cambia al
guardar. El de verdad son seis huecos reservados de una vez, cada uno por su lado pero a la misma
distancia: los llenos se reconocen por el Pokémon y los libres por cómo los deja el juego. Quién
viaja contigo lo dice el último sitio que cambie de los que coincidían con el equipo. Las demás
copias (la del combate, la de un menú) solo dicen cómo está cada uno.

En una partida recién empezada no hay nada guardado con lo que comparar. En Espada y Escudo se lee
de la memoria quién es el jugador, y solo valen seis huecos en los que todos sean suyos.
"""
from __future__ import annotations

import gzip
import itertools
import struct
import time
from collections import defaultdict
from dataclasses import dataclass, field, replace

from . import memory, pkm89
from .fight89 import Fight
from .pkm67 import Mon, Snapshot, _crypt
from .pkm89 import BOX_SLOTS, EB, Game, Save

BLOCK_MIN, BLOCK_MAX = 64 << 20, 16 << 30
CONSOLE = 4 << 30               # la consola entera, si el juego no está visto desde dos sitios
MEM_FREE, MAPPED = 0x10000, 0x40000
CHUNK, EDGE = 4 << 20, 64
PAGES = 512                     # las que se preguntan de una vez
SLICE_LOST, SLICE_FOUND = .12, .025     # s de búsqueda por turno: con prisa o sin ella
NEAR = 2 << 20
PAGE, ARENA = 4096, 64 << 20
REST, REST_LONG = 45.0, 300.0
MISSES = 20
BOX_EVERY = 4
MARK = 268                      # en el bloque de las medallas de Espada y Escudo
AROUND = 0x8000                 # hasta dónde se mira alrededor de un Pokémon suelto
GAP_MAX = 0x1800                # lo más separados que pueden estar dos huecos del equipo
LEAVES = 12                     # lecturas seguidas sin alguien antes de darlo por ido
STAYS = 3                       # veces que se ve a uno nuevo suelto antes de creérselo
TRIES = 4
WHO_NEAR = 0x10000              # hasta dónde se buscan los datos del jugador si no están en su sitio
FREE_MAX = 50_000               # huecos libres que se apuntan en una búsqueda
COPIES = 12                     # copias sueltas de un mismo Pokémon que se vigilan


@dataclass(frozen=True)
class Block:
    """Memoria del juego seguida. `twin` es la misma, vista por donde la usa el juego."""
    at: int
    size: int
    twin: int


def find_blocks(regions) -> list[Block]:
    """Los trozos grandes de la memoria del juego, el mayor primero."""
    whole, runs, last = defaultdict(int), [], None
    for at, alloc, size, state, protect, kind in regions:
        if state != MEM_FREE:
            whole[alloc] += size
        if state != memory.MEM_COMMIT or kind != MAPPED:
            continue
        free = protect == memory.PAGE_READWRITE
        if last and last[0] + last[1] == at:
            last[1] += size
            last[2] = last[2] and free
        else:
            last = [at, size, free, alloc]
            runs.append(last)
    runs = [r for r in runs if BLOCK_MIN <= r[1] <= BLOCK_MAX]
    seen, out = defaultdict(list), []
    for at, size, free, alloc in runs:
        if whole[alloc] < CONSOLE:
            seen[size].append((at, free))
    for size, places in seen.items():
        if len(places) >= 2:
            clean = next((p for p in reversed(places) if p[1]), None)
            if clean:
                out.append(Block(clean[0], size, next(p[0] for p in places if p is not clean)))
    if not out:                                 # otro modo de memoria: la consola entera
        out = [Block(at, size, at) for at, size, free, alloc in runs if whole[alloc] >= CONSOLE and free]
    return sorted(out, key=lambda b: -b.size)


@dataclass
class Table:
    """Un sitio donde está el equipo, uno detrás de otro."""
    at: int
    stride: int
    main: bool = False               # el de siempre o el que lleva la cuenta
    apart: bool = False              # huecos sueltos, sin la parte del equipo al lado
    agrees: bool = False             # sus miembros son los del equipo: si cambian, cambia el equipo
    lacks: int = 0
    late: set[str] = field(default_factory=set)      # ya están en el PC y aquí aún salen
    counted: bool = False            # detrás lleva cuántos son
    raw: bytes = b""
    party: list[Mon] = field(default_factory=list)
    when: dict[str, float] = field(default_factory=dict)     # último cambio de cada uno
    changed: float = 0.0
    misses: int = 0


@dataclass
class Copy:
    """Un Pokémon suelto."""
    raw: bytes
    mon: Mon
    when: float = 0.0
    misses: int = 0


class LiveSwitch:
    def __init__(self, mem, game: Game, key: str, spot=None, clock=time.monotonic):
        self.mem, self.game, self.kind, self.key, self.clock = mem, game, game.kind, key, clock
        spot = spot if isinstance(spot, dict) else {}
        known = game.spot or (None, None)
        self.apart = [list(x) for x in spot.get("huecos", [])][:8]
        self.fight = Fight(mem, self.kind, dict.fromkeys([*spot.get("combate", []), *game.fight]),
                           spot.get("pantalla"))
        self.homes = spot.get("equipo") or (known[0] and [known[0], self.kind.party])
        self.box_home = spot.get("cajas") or known[1]
        self.badge_home = spot.get("medallas")
        self.others = [list(x) for x in spot.get("otros", [])][:8]
        self.refs: set[str] = set()
        self.known: set[str] = set()
        self.saved: list[Mon] = []               # el equipo de la partida guardada
        self.team: list[Mon] = []                # el de ahora
        self.owner: int | None = None
        self.empty = bytes(8) + _crypt(bytes(self.kind.stored - 8), 0)       # un hueco sin nadie
        self.hurry = False                       # hay que volver a buscar cuanto antes
        self.missed: set[str] = set()            # los que solo se han visto al guardar
        self.dump: bytes = b""                   # lo que había cerca de ellos, para averiguar por qué
        self._told_at = 0.0
        self._fresh: dict[int, tuple[Mon, int]] = {}             # nuevos vistos sueltos
        self._tested: dict[int, list[int]] = {}
        self._boxed_now: set[str] = set()
        self._starts: list[tuple[int, int]] = [game.slots] if game.slots else []     # sin partida guardada
        self._seen_start = ((), 0)
        self._starting = 0
        self._who = [game.who]
        self.save = Save()
        self.blocks: list[Block] = []
        self.tables: dict[int, Table] = {}
        self.copies: dict[int, Copy] = {}
        self.boxes: dict[int, bytes] = {}
        self.boxed: dict[str, Mon] = {}
        self.badges: tuple[int, bytes, bool] | None = None       # dirección, bytes, ¿han cambiado?
        self.log: list[str] = []
        self._pass = None
        self._turn = self._passes = 0
        self._told = None
        self._last: dict[str, int | None] = {}   # los PS de cada uno en la última lectura
        self._blind = float("-inf")              # la última vez que se perdió un combate

    @property
    def base(self) -> int:
        return self.blocks[0].at if self.blocks else 0

    @property
    def spot(self) -> dict | None:
        """Dónde estaba cada cosa, contado desde el principio, para la próxima vez."""
        if not self.blocks:
            return None
        end = self.base + self.blocks[0].size
        inside = [t for t in self.tables.values() if self.base <= t.at < end]
        home = max((t for t in inside if t.main), key=lambda t: t.changed, default=None)
        out = {"equipo": [home.at - self.base, home.stride] if home else self.homes,
               "cajas": next((a - self.base for a in self.boxes if self.base <= a < end), self.box_home),
               "medallas": self.badges[0] - self.base if self.badges else self.badge_home,
               "huecos": self.apart, "combate": self.fight.spots, "pantalla": self.fight.screen,
               "otros": self.others}
        return {k: v for k, v in out.items() if v} or None

    @property
    def direct(self) -> bool:
        """¿Se ve el equipo entero, o solo cómo están los que ya había al guardar?"""
        return any(t.agrees and (not t.counted or self._told_at < t.changed < self.clock() - 15)
                   for t in self.tables.values())

    def know(self, snap: Snapshot, save: Save | None = None):
        """Lo que dice la partida guardada. Al guardar, es la verdad."""
        refs = {m.ref for m in snap.party}
        if self.saved and refs != {m.ref for m in self.team}:
            self.missed = refs - {m.ref for m in self.team}
            self.log.append(f"al guardar son {len(refs)} y en directo se veían {len(self.team)}")
            self.hurry = True                       # ahora hay más por lo que reconocer el sitio
        self.saved, self.team = snap.party, list(snap.party)
        owners = [m.owner for m in snap.party]
        self.owner = snap.trainer or (max(owners, key=owners.count) if owners else None)
        self.refs = refs
        self.known |= refs | {m.ref for m in snap.boxes or []}
        self._boxed_now = {m.ref for m in snap.boxes or []}
        self.save = save or self.save
        self.boxed = {r: m for r, m in self.boxed.items() if r not in self.known}
        self._fresh.clear()
        self._told_at = self.clock()
        self._agree()

    # --- buscar
    def scan(self, pause=lambda: None) -> float:
        """Un turno de búsqueda. Devuelve cuánto esperar hasta el siguiente."""
        if self.hurry:
            self._pass, self.hurry, self._passes = None, False, 0
        if self._pass is None:
            self.blocks = find_blocks(self.mem.map())
            told = [(hex(b.size), b.at != b.twin) for b in self.blocks]
            if told != self._told:
                self._told = told
                self.log.append("memoria del juego: " + (", ".join(
                    f"{b.size >> 20} MB{'' if b.at != b.twin else ' (consola entera)'}"
                    for b in self.blocks[:4]) or "aún no está"))
            if not self.blocks:
                return 4.0
            self._usual_places()
            self._pass = self._search()
        end = time.perf_counter() + (SLICE_FOUND if self._real() or self._passes > 1 else SLICE_LOST)
        for _ in self._pass:
            if time.perf_counter() >= end:
                return 0.0
        self._pass = None
        self._passes += 1
        if not self._real():
            return 6.0 if not self.tables or self._passes < 4 else REST      # falta el equipo de verdad
        return REST_LONG if self.fight.spots else REST

    def _usual_places(self):
        """Donde estaba la otra vez. Leer ahí cuesta tan poco que se prueba siempre."""
        for b in self.blocks[:1]:
            if self.homes and not self._main() and self.homes[0] < b.size:
                self._add(b.at + self.homes[0], self.homes[1], main=True)
            for at, stride in self.apart:
                if at < b.size:
                    self._add(b.at + at, stride, apart=True)
            if self.box_home and not self.boxes and self.box_home < b.size:
                self._watch_boxes(b.at + self.box_home)
            if self.badge_home and not self.badges and self.badge_home < b.size:
                self._watch_badges(b.at + self.badge_home)

    def _real(self) -> bool:
        """¿Se ha encontrado algo más que el equipo de la partida guardada?"""
        return any(not t.counted for t in self.tables.values())

    def _main(self) -> list[Table]:
        return [t for t in self.tables.values() if t.main]

    def _search(self):
        """Recorre la memoria a trozos: cede el turno después de cada uno."""
        # Sin ceros al final: en las zonas vacías, que son muchas, buscarlos cuesta diez veces más
        heads = {bytes.fromhex(r)[::-1].rstrip(b"\0") for r in self.refs} - {b""}
        box, before = self._box_landmark()
        badge, ahead = self._badge_landmark()
        cards = [(self.fight.head(f), f, m.dex) for m in self.team if (f := self.fight.facts(m))]
        libre = self.empty[8:40] if self._new_game else b""
        hits, free, seen = [], [], 0
        for b in self.blocks:
            for at, size in itertools.chain(self._near(b), self._arena(b), self._used(b)):
                for off, data in self.mem.chunks(at, size, CHUNK, EDGE):
                    seen += 1
                    for want in heads:
                        hits += [a for a in self._all(data, want, at + off)
                                 if not any(data[a - at - off + 4:a - at - off + 6])]
                    if len(free) < FREE_MAX:
                        free += [a - 8 for a in self._all(data, libre, at + off)]
                    for a in self._all(data, box, at + off):
                        self._watch_boxes(a - before)
                    for a in self._all(data, badge, at + off):
                        self._watch_badges(a - ahead)
                    for head, f, dex in cards:       # fichas de combate, estén donde estén
                        for a in self._all(data, head, at + off):
                            self._card(a, f, dex)
                    yield
        if free and self._new_game:
            self._starts = [*self._starts[:1], *self._rows(sorted(set(free)))][:64]
        hits = sorted(set(hits))                     # lo de cerca se mira dos veces
        fresh = [h for h in hits if not any(t.at <= h < t.at + 6 * t.stride for t in self.tables.values())]
        for h in fresh:
            if not any(t.at <= h < t.at + 6 * t.stride for t in self.tables.values()):
                self._try(h, hits)
                yield
        told = len(hits), len(self.tables), len(self.copies)
        self.log.append(f"búsqueda: {seen * CHUNK >> 20} MB, {told[0]} apariciones, "
                        f"{told[1]} equipos, {told[2]} sueltos")
        self._explain(hits)

    def _card(self, at: int, f, dex: int):
        spot = at + 4 - self.base
        if spot not in self.fight.spots and 0 <= spot < self.blocks[0].size \
                and self.fight.find(self.mem.read(at, 64), f, dex):
            self.fight.spots = [spot, *self.fight.spots][:8]
            self.log.append(f"combate: puede haber una ficha en +{spot:#x}")

    def _explain(self, hits: list[int]):
        """Dónde estaba cada uno y qué tenía cerca: es lo que hace falta si algo no se ve."""
        for h in hits[:12]:
            near = self._around(h)
            who = pkm89.mon(self.mem.read(h, self.kind.stored), self.kind)
            what = "equipo" if any(t.at <= h < t.at + 6 * t.stride for t in self.tables.values()) else \
                "suelto" if h in self.copies else "nada"
            gaps = [f"{a - h:+#x}{'' if m else ' libre'}" for a, m in sorted(near.items()) if a != h]
            self.log.append(f"  {who.ref if who else '?'} en +{h - self.base:#x} ({what}); cerca: "
                            f"{', '.join(gaps[:12]) or 'nadie'}")
        if self.missed:
            self._photo([(h - AROUND, 2 * AROUND) for h in hits[:12]])
            self.missed = set()

    def _photo(self, places):
        self.dump = gzip.compress(b"".join(
            struct.pack("<QI", at - self.base & (1 << 64) - 1, len(raw)) + raw
            for at, size in places if (raw := self.mem.read(at, size))))

    def _near(self, b: Block):
        """Alrededor de lo conocido, lo primero: ahí suelen estar las cajas y las medallas."""
        if b is self.blocks[0]:
            for t in self._main()[:1]:
                if b.at <= t.at < b.at + b.size:
                    start = max(b.at, t.at - NEAR)
                    yield start, min(b.at + b.size, t.at + NEAR) - start

    def _arena(self, b: Block):
        """Donde el juego monta los combates: las fichas que falten no andarán lejos."""
        if b is self.blocks[0] and self.fight.spots:
            low = max(0, min(self.fight.spots) - ARENA) & -PAGE
            high = min(b.size, max(self.fight.spots) + ARENA) & -PAGE
            if low < high:
                yield from self._used(Block(b.at + low, high - low, b.twin + low))

    @staticmethod
    def _all(data, want: bytes, base: int) -> list[int]:
        out, i = [], data.find(want) if want else -1
        while 0 <= i < CHUNK:
            out.append(base + i)
            i = data.find(want, i + 1)
        return out

    def _used(self, b: Block):
        """Las partes del bloque que el juego ha usado: (dirección, tamaño)."""
        start, total = None, b.size >> 12
        for page in range(0, total, PAGES):
            n = min(PAGES, total - page)
            views = {self.mem.in_use(x + (page << 12), n) for x in {b.at, b.twin}}
            if None in views:                                # no se sabe: se miran todas
                views = {b"\1" * n}
            flags = bytes(map(max, *([v[i] & 1 for i in range(n)] for v in views), [0] * n))
            i = 0
            while i < n:
                on, j = flags[i] & 1, i
                while j < n and flags[j] & 1 == on:
                    j += 1
                if on and start is None:
                    start = page + i
                elif not on and start is not None:
                    yield b.at + (start << 12), page + i - start << 12
                    start = None
                i = j
            if start is not None and page + n - start >= 8 * PAGES:
                yield b.at + (start << 12), page + n - start << 12
                start = None
        if start is not None:
            yield b.at + (start << 12), total - start << 12

    def _try(self, at: int, hits: list[int]):
        """¿Es de un equipo o está suelto?"""
        raw = self.mem.read(at, self.kind.party) or self.mem.read(at, self.kind.stored)
        m = pkm89.mon(raw, self.kind) if raw else None
        if m is None or m.ref not in self.known:
            return
        if any(a <= at < a + len(b) for a, b in self.boxes.items()):
            return
        if m.hp is not None:
            near = sorted({abs(h - at) for h in hits if self.kind.party <= abs(h - at) < 0x800})
            for stride in near or [self.kind.party]:
                first = at
                for _ in range(5):
                    if pkm89.mon(self.mem.read(first - stride, self.kind.party), self.kind) is None:
                        break
                    first -= stride
                if self._add(first, stride):
                    return
        if self._lattice(at, m.ref):
            return
        mine = [a for a, c in self.copies.items() if c.mon.ref == m.ref]
        if at not in self.copies and len(mine) < COPIES:
            self.copies[at] = Copy(raw, self._healthy(m, []))

    def _around(self, at: int, reach: int = AROUND) -> dict[int, Mon | None]:
        """Los Pokémon y los huecos libres que hay cerca de una dirección. Un libre es None."""
        first = at - reach
        raw = self.mem.read(first, 2 * reach + self.kind.stored)
        if not raw:                                 # justo al principio o al final del bloque
            first = at
            raw = self.mem.read(at, reach)
        out: dict[int, Mon | None] = {first + i - 8: None for i in self._all(raw, self.empty[8:], 0)
                                      if i >= 8 and not any(raw[i - 8:i])}
        n, shift = self.kind.stored, (at - first) % 8
        heads = struct.unpack_from(f"<{(len(raw) - shift) // 8}Q", raw, shift)
        for i, q in enumerate(heads):
            if not q & 0xFFFFFFFF or q >> 32 & 0xFFFF or not q >> 48:
                continue
            i = shift + i * 8
            tested = self._tested.setdefault(first + i, [0, 0])
            if tested[0] != q:
                tested[:] = q, 0
            if tested[1] >= TRIES:
                continue
            m = pkm89.mon(raw[i:i + n], self.kind)
            if m:
                tested[1] = 0
                out[first + i] = m
            else:
                tested[1] += 1
        return out

    def _lattice(self, at: int, ref: str) -> bool:
        """¿Es uno de seis huecos separados siempre lo mismo?"""
        near = self._around(at)
        order = [m.ref for m in self.team]
        index = order.index(ref) if ref in order else 0
        for d in sorted({abs(a - at) for a in near if self.kind.stored <= abs(a - at) <= GAP_MAX}):
            low = high = at
            while low - d in near:
                low -= d
            while high + d in near:
                high += d
            many = (high - low) // d + 1
            if many < 6:
                continue
            for first in dict.fromkeys((at - index * d, low, high - 5 * d)):
                if low <= first <= high - 5 * d and first <= at <= first + 5 * d \
                        and self._add(first, d, apart=True):
                    return True
        return False

    def _add(self, at: int, stride: int, main=False, apart=False) -> bool:
        if at in self.tables:
            return True
        if apart and any(a <= at < a + len(b) for a, b in self.boxes.items()):
            return False
        t = Table(at, stride, apart=apart)
        raw = self._raw(t)
        if not raw:
            return False
        party = self._party(raw, t)
        refs = {m.ref for m in party or []}
        if not party or len(party) == 1 < len(self.refs) and not main or not self.known & refs:
            return False
        t.counted = not apart and stride == self.kind.party and raw[-1] == len(party)
        t.main = not apart and (main or t.counted or len(party) == len(self.refs) and not self._main())
        t.raw, t.party = raw, party
        self.tables[at] = t
        where = at - self.base
        if not t.main and not apart and 0 <= where < self.blocks[0].size and [where, stride] not in self.others:
            self.others = [*self.others, [where, stride]][-8:]
        if apart and 0 <= where < self.blocks[0].size and [where, stride] not in self.apart:
            self.apart = [*self.apart, [where, stride]][-8:]
        self.log.append(f"{'huecos del ' if apart else ''}equipo en +{where:#x}, cada {stride}, son {len(party)}"
                        f"{'' if t.main else ' (copia)'}")
        # Encontrado tarde: si están todos los que había y alguno más, los de más son nuevos
        if refs > {m.ref for m in self.team} and (t.counted or self._welcome(t)):
            self._adopt(t, self.clock())
        t.agrees = refs == {m.ref for m in self.team}
        if t.agrees and apart:
            # Lo que no cuadre con lo guardado ha pasado después, antes de encontrar este sitio
            was = {m.ref: m for m in self.team}
            t.when = {m.ref: max(self._told_at, 1e-6) for m in party
                      if (m.dex, m.level, m.nick) != (was[m.ref].dex, was[m.ref].level, was[m.ref].nick)
                      or m.hp is not None and m.hp != was[m.ref].hp}
        if t.agrees and t.main:
            self.team = list(party)                 # en su orden
        return True

    def _raw(self, t: Table) -> bytes:
        size = 5 * t.stride + self.kind.stored if t.apart else 6 * t.stride + 1
        raw = self.mem.read(t.at, size)
        return raw if len(raw) == size else b""

    def _party(self, raw: bytes, t: Table) -> list[Mon] | None:
        """Los Pokémon de la tabla, o None si no cuadra (se pilló a medio escribir)."""
        out: list[Mon] = []
        many = raw[-1] if t.counted and 1 <= raw[-1] <= 6 else 6
        for i in range(many):
            one = raw[i * t.stride:i * t.stride + (self.kind.stored if t.apart else self.kind.party)]
            if not any(one[:4]):
                if t.apart:
                    continue
                break
            m = pkm89.mon(one, self.kind)
            if m is None or m.hp is None and not t.apart:
                if t.raw or t.apart or not out:     # al buscarla, el equipo acaba donde deja de cuadrar
                    return None
                break
            if any(x.ref == m.ref for x in out):
                if t.apart:
                    continue
                break
            out.append(self._healthy(m, t.party))
        return out or None

    def _healthy(self, m: Mon, before) -> Mon:
        """Los PS que tiene van con el Pokémon aunque los máximos estén en otra parte. Un cero solo
        se cree si antes se le han visto PS: también puede ser que ahí no los apunte."""
        if m.hp is not None or self.kind.hp >= self.kind.stored:
            return m
        d = pkm89.opened(m.raw, self.kind)
        hp = struct.unpack_from("<H", d, self.kind.hp)[0]
        seen = any(x.ref == m.ref and x.hp is not None for x in before)
        return replace(m, hp=hp) if 0 < hp < 1000 or not hp and seen else m

    # --- una partida sin guardar todavía
    @property
    def _new_game(self) -> bool:
        return bool(self.game.who) and not self.team and not self.saved

    def _rows(self, free: list[int]) -> list[tuple[int, int]]:
        """Dónde puede empezar un equipo a medio llenar, según los huecos libres: (sitio, salto)."""
        have, out = set(free), {}
        for i, a in enumerate(free):
            for b in free[i + 1:i + 6]:
                d = b - a
                if d > GAP_MAX:
                    break
                if d < self.kind.stored or a - d in have:
                    continue
                n = 2
                while n < 6 and a + n * d in have:
                    n += 1
                if n < 6:
                    out[a - (6 - n) * d - self.base, d] = n
        return sorted(out, key=lambda x: -out[x])

    def _players(self) -> set[int]:
        """El número de entrenador del jugador, sacado de la memoria del juego."""
        def look():
            found = {pkm89.trainer_at(self.mem.read(self.base + x, 0x110), 0, self.game.code) for x in self._who}
            return found - {None}
        if not look() and not self._starting % 20:
            first = self.game.who - WHO_NEAR
            raw = self.mem.read(self.base + first, 2 * WHO_NEAR)
            self._who = [self.game.who] + [first + i for i in range(0, len(raw) - 0x110, 8)
                                           if pkm89.trainer_at(raw, i, self.game.code)][:8]
        return look()

    def _begin(self):
        """El primer equipo, sin partida guardada. Todos tienen que ser del jugador y estar capturados,
        y los huecos de detrás, libres como los deja el juego: así no se cuela el de un rival."""
        players = self._players()
        self._starting += 1
        for at, stride in self._starts if players else ():
            t = Table(self.base + at, stride, apart=True)
            raw = self._raw(t)
            party = self._party(raw, t) if raw else None
            n = self.kind.stored
            if not party or any(raw[i * stride:i * stride + n] != self.empty for i in range(len(party), 6)):
                continue
            owner = party[0].owner
            if owner not in players or any(m.owner != owner or not pkm89.opened(m.raw, self.kind)[self.kind.ball]
                                           for m in party):
                continue
            refs = tuple(m.ref for m in party)
            self._seen_start = refs, self._seen_start[1] + 1 if self._seen_start[0] == refs else 1
            if self._seen_start[1] >= STAYS:
                self.log.append("partida sin guardar: el equipo se ha encontrado por el entrenador")
                self.owner, self.team = owner, list(party)
                self.refs = set(refs)
                self.known |= self.refs
                self._told_at, self.hurry = self.clock(), True      # ya se puede buscar lo demás
                self._add(t.at, stride, apart=True)
            return
        self._seen_start = (), 0

    # --- quién viaja contigo
    def _mine(self, m: Mon) -> bool:
        """¿Capturado y tuyo? Los salvajes y los de otros entrenadores también andan por la memoria."""
        d = pkm89.opened(m.raw, self.kind)
        return m.owner == self.owner and m.ref not in self._boxed_now and bool(d and d[self.kind.ball])

    def _welcome(self, t: Table) -> bool:
        have = {m.ref for m in self.team}
        return all(self._mine(m) for m in t.party if m.ref not in have)

    def _agree(self):
        refs = {m.ref for m in self.team}
        for t in self.tables.values():
            t.agrees, t.lacks, t.late = {m.ref for m in t.party} == refs, 0, set()

    def _adopt(self, t: Table, now: float):
        old, new = {m.ref for m in self.team}, {m.ref for m in t.party}
        gone, came = old - new, new - old
        self.log.append(f"equipo: de {len(old)} a {len(new)} (+{t.at - self.base:#x})")
        keep = [m for m in self.team if m.ref not in gone]
        self.team = list(t.party) if t.counted else keep + [m for m in t.party if m.ref in came]
        t.changed = now
        self._agree()

    def _follow(self, t: Table, before: list[str], now: float):
        """La tabla ha cambiado o le falta alguien: ¿cambia el equipo?"""
        old, new = {m.ref for m in self.team}, {m.ref for m in t.party}
        if new == old:
            t.agrees, t.lacks, t.late = True, 0, set()
            if [m.ref for m in t.party] != before and set(before) == new:
                self.team = list(t.party)           # los has cambiado de orden
            return
        if t.counted:
            if before != [m.ref for m in t.party]:
                self._adopt(t, now)
            return
        t.late &= new
        if not t.agrees or t.late or self._fighting(t) or not self._welcome(t):
            return
        if old - new:                               # se va alguien: puede ser la copia del combate, al acabar
            t.lacks += 1
            if t.lacks < LEAVES:
                return
        self._adopt(t, now)

    def _newcomers(self, now: float):
        """Un recién capturado aparece junto a los demás aunque no se sepa cómo están colocados."""
        spots = sorted(self.copies) + [t.at for t in self.tables.values() if t.apart]
        have = {m.ref for m in self.team}
        if not spots or len(have) >= 6 or any(t.apart and (t.lacks or self.fight.cards)     # ya lo dirá él
                                              and not self._fighting(t) for t in self.tables.values()):
            return
        seen = {m.ref: m for m in self._around(spots[self._turn // BOX_EVERY % len(spots)]).values()
                if m and m.ref not in self.known and m.ref not in have and self._mine(m)}
        for ref, m in seen.items():
            times = self._fresh.get(ref, (m, 0))[1] + 1
            self._fresh[ref] = m, times
            if times >= STAYS and len(self.team) < 6:
                self.log.append("equipo: uno nuevo, visto suelto")
                self.team = [*self.team, self._healthy(m, [])]
                self._fresh.pop(ref)
                self._agree()
                self.hurry = True                   # con dos ya se puede saber cómo están colocados

    # --- medallas (Espada y Escudo)
    def _badge_landmark(self) -> tuple[bytes, int]:
        """Un trozo fácil de reconocer cerca de las medallas y a qué distancia está de ellas."""
        misc = self.save.facts.get("medallas", b"")
        if self.kind is not EB or self.badges or not any(misc[4:8]):
            return b"", 0
        if sum(map(bool, misc[:8])) >= 3:           # las medallas y, detrás, el dinero
            return misc[:8].rstrip(b"\0"), 0
        # Al empezar no hay casi nada escrito: se busca una marca que el juego pone más adelante
        mark = misc[MARK:MARK + 16]
        return (mark, MARK) if mark == b"\xff" * 8 + bytes(8) else (b"", 0)

    def _watch_badges(self, at: int):
        want = self.save.facts.get("medallas", b"")[:MARK + 8]
        raw = self.mem.read(at, len(want)) if want else b""
        # Lo de alrededor tiene que ser casi igual que lo guardado. El dinero puede haber cambiado
        if raw and any(raw[4:8]) and raw[1:4] == want[1:4] and raw[MARK:] == want[MARK:] \
                and sum(a == b for a, b in zip(raw, want)) >= len(want) * .9:
            self.badges = at, raw[:8], False
            self.log.append(f"medallas en +{at - self.base:#x} (valor {raw[0]})")

    def _done(self) -> dict[int, bool] | None:
        if not self.badges:
            return None
        at, old, moved = self.badges
        raw = self.mem.read(at, 8)
        if not raw or any(raw[1:4]) or raw[0] and pkm89.badges(raw[0]) < pkm89.badges(old[0]):
            self.badges = None                      # ese sitio ya es otra cosa: se vuelve a buscar
            return None
        if raw[0] != old[0]:
            self.log.append(f"medallas: de {old[0]} a {raw[0]}")
        self.badges = at, raw, moved or raw[0] != old[0]
        if not self.badges[2]:
            return None
        return pkm89.progress({**self.save.facts, "medallas": raw}, self.key)

    # --- las cajas
    @property
    def _boxes_size(self) -> int:
        return self.game.boxes * BOX_SLOTS * self.game.slot

    def _box_landmark(self) -> tuple[bytes, int]:
        """El primer Pokémon guardado en una caja y a qué distancia está del principio."""
        if self.boxes:
            return b"", 0
        for off in range(0, len(self.save.box), self.game.slot):
            raw = self.save.box[off:off + self.game.slot]
            if any(raw[:4]) and pkm89.mon(raw, self.kind):
                return raw[:48], off
        # Cajas vacías: en Espada y Escudo un hueco libre no va a ceros y también se reconoce
        return (self.save.box[:48], 0) if any(self.save.box[:48]) else (b"", 0)

    def _slot(self, raw: bytes) -> bool:
        return not any(raw[:4]) or pkm89.opened(raw, self.kind) is not None

    def _watch_boxes(self, at: int):
        slot = self.game.slot
        if not self.save.box or any(a <= at < a + len(b) for a, b in self.boxes.items()):
            return
        raw = self.mem.read(at, self._boxes_size)
        if not raw:
            return
        heads = [(raw[i:i + 4], self.save.box[i:i + 4]) for i in range(0, len(raw), slot)]
        used = [a == b for a, b in heads if any(a) or any(b)]
        # Tiene que haber alguien y coincidir casi todos; si están vacías, ser iguales byte a byte
        same = sum(used) >= len(used) * .8 if used else any(raw) and raw == self.save.box
        if same and \
                all(self._slot(raw[i:i + slot]) for i in range(0, BOX_SLOTS * slot, slot)):
            self.boxes[at] = raw
            self._new_in(raw, self.save.box)
            self.log.append(f"cajas en +{at - self.base:#x}")

    def _new_in(self, raw: bytes, old: bytes) -> bool:
        """Apunta quién hay nuevo. Devuelve False si algún hueco no tiene sentido."""
        for i in range(0, len(raw), self.game.slot):
            one = raw[i:i + self.game.slot]
            if one != old[i:i + self.game.slot]:
                if not self._slot(one):
                    return False
                m = pkm89.mon(one, self.kind) if any(one[:4]) else None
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
                self._stored(raw)
            else:
                del self.boxes[at]                  # a medio escribir o ya es otra cosa: se rebusca
                self._usual_places()

    def _stored(self, raw: bytes):
        """Quién está en las cajas ahora mismo: el que acaba de llegar ya no viaja contigo."""
        now = {pkm89.ref_of(raw[i:i + 4]) for i in range(0, len(raw), self.game.slot) if any(raw[i:i + 4])}
        left = {m.ref for m in self.team} & (now - self._boxed_now)
        self._boxed_now = now
        if left and len(left) < len(self.team):
            self.team = [m for m in self.team if m.ref not in left]
            self.log.append(f"equipo: {len(left)} al PC")
            # Si has cambiado uno por otro, el sitio del equipo no va a coincidir: no se deja de seguir
            mine = [t for t in self.tables.values() if t.agrees]
            self._agree()
            for t in mine:
                t.agrees, t.late = True, left & {m.ref for m in t.party}

    # --- leer
    def _look_at_tables(self, now: float):
        for t in list(self.tables.values()):
            raw = self._raw(t)
            if raw == t.raw:
                t.misses = 0
                # Falta alguien, o llegó uno que las cajas aún daban por suyo: se vuelve a mirar
                if t.lacks or t.agrees and {m.ref for m in t.party} != {m.ref for m in self.team}:
                    self._follow(t, [m.ref for m in t.party], now)
                continue
            party = self._party(raw, t) if raw else None
            if party is None or not self.known & {m.ref for m in party}:
                t.misses += 1
                if t.misses >= MISSES:
                    del self.tables[t.at]
                    self.log.append(f"el equipo ya no está en +{t.at - self.base:#x}")
                continue
            old = {m.ref: m for m in t.party}
            for m in party:
                if old.get(m.ref) != m:
                    t.when[m.ref] = t.changed = now
            if [m.ref for m in party] != [m.ref for m in t.party]:
                t.changed = now
            before = [m.ref for m in t.party]
            t.misses, t.raw, t.party = 0, raw, party
            self._follow(t, before, now)
        for at, stride in self.others:              # la del combate vuelve a su sitio cada vez
            if self.blocks and self.base + at not in self.tables:
                head = self.mem.read(self.base + at, 8)
                if head and head[4:6] == b"\0\0" and any(head[:4]) and pkm89.ref_of(head) in self.known:
                    self._add(self.base + at, stride)

        for at, stride in self.apart:               # los del combate, también: así se sabe que empieza
            if self.blocks and self.base + at not in self.tables:
                head = self.mem.read(self.base + at, 8)
                if head and any(head[:4]) and pkm89.ref_of(head) in self.refs \
                        and self._add(self.base + at, stride, apart=True) \
                        and not self.fight.cards and now - self._blind > 60:
                    self._blind, self.hurry = now, True

    def _look_at_copies(self, now: float):
        for at, c in list(self.copies.items()):
            raw = self.mem.read(at, len(c.raw))
            if raw == c.raw:
                c.misses = 0
                continue
            m = pkm89.mon(raw, self.kind) if raw else None
            if m is None or m.ref != c.mon.ref:
                c.misses += 1
                if c.misses >= MISSES:
                    del self.copies[at]
                continue
            m = self._healthy(m, [c.mon])
            if m != c.mon:
                c.when = now
            c.raw, c.mon, c.misses = raw, m, 0

    def read(self) -> Snapshot | None:
        """Cómo está el equipo ahora mismo; None si no se sabe nada nuevo."""
        now = self.clock()
        if self._new_game and self.blocks:
            self._begin()
        self._look_at_tables(now)
        self._look_at_copies(now)
        self._look_at_fight(now)
        if not self._turn % BOX_EVERY:
            self._newcomers(now)
        self._look_in_boxes()
        if not self.team or not self.tables and self.team == self.saved \
                and not any(c.when for c in self.copies.values()):
            return None
        latest = {m.ref: (0.0, m) for m in self.team}
        # Lo que hay entre las fichas de un combate va con los cálculos: se adelanta a la pantalla
        for when, m in [(t.when.get(m.ref, 0.0), m) for t in self.tables.values()
                        if not self._fighting(t) for m in t.party] \
                + [(c.when, c.mon) for a, c in self.copies.items() if not self.fight.between(a - GAP_MAX, a + GAP_MAX)]:
            if m.ref in latest and when > latest[m.ref][0]:
                latest[m.ref] = when, m if m.hp is not None else self._as_was(m, latest[m.ref][1])
        party = [self.fight.tell(m, when) for when, m in (latest[x.ref] for x in self.team)]
        self._last = {m.ref: m.hp for m in party}
        self.refs = {m.ref for m in party}
        self.known |= self.refs
        return Snapshot(party, boxes=[m for r, m in self.boxed.items() if r not in self.refs] or None,
                        done=self._done())

    def _fighting(self, t: Table) -> bool:
        """¿Es el equipo del combate? Cada hueco lleva al lado su ficha."""
        return t.apart and self.fight.between(t.at - t.stride, t.at + 6 * t.stride)

    def _look_at_fight(self, now: float):
        if not self.blocks or not self.tables:
            return
        b = self.blocks[0]
        # Los PS que se conocen ahora, con los máximos si no ha cambiado de nivel desde que se guardó
        tops = {m.ref: (m.level, m.max_hp) for m in self.saved}
        fresh = {m.ref: (t.when.get(m.ref, 0.0), m) for t in sorted(
            self.tables.values(), key=lambda t: t.changed) if not self._fighting(t) for m in t.party}
        team = []
        for m in self.team:
            m = fresh.get(m.ref, (0, m))[1]
            level, top = tops.get(m.ref, (0, None))
            team.append(replace(m, max_hp=m.max_hp or (top if level == m.level else None)))
            # Los PS han bajado en el equipo sin haberlo visto venir: ha habido un combate a ciegas
            was = self._last.get(m.ref)
            if was and m.hp is not None and m.hp < was and not self.fight.cards and now - self._blind > 60:
                self._blind, self.hurry = now, True
                self.log.append("combate: ha terminado sin encontrar las fichas")
                self._photo([(b.at + at - AROUND, 6 * gap + 2 * AROUND) for at, gap in self.apart])
        self.fight.look(b.at, b.at + b.size, self.apart, team, now)
        if self.fight.started and self.fight.screen is None and now - self._blind > 60:
            self._blind, self.hurry = now, True     # falta el grupo de la pantalla
        self.fight.started = False
        self.log += self.fight.log
        self.fight.log.clear()

    @staticmethod
    def _as_was(m: Mon, before: Mon) -> Mon:
        return replace(m, hp=before.hp, max_hp=before.max_hp)
