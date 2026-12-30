"""Los PS y la experiencia durante un combate de Switch. Solo lectura.

Mientras dura un combate, el equipo se queda como estaba: el juego lleva la cuenta aparte, en una
ficha por Pokémon, y la vuelca al acabar. Esa ficha no lleva suma de control. Se reconoce por lo que
ya se sabe de cada uno: experiencia, especie, PS máximos y PS, seguidos o casi.

El juego calcula el turno entero de golpe y luego lo va enseñando. Por eso hay varios juegos de fichas
(«grupos»): el de los cálculos, que se adelanta, y el de la pantalla, que llega a lo mismo segundos
después. El panel no puede adelantarse: solo cuenta lo que dice el de la pantalla. Se sabe cuál es
porque va por detrás. Mientras no se sepa, un cambio se guarda hasta que empieza el turno siguiente
(para entonces ya se ha visto), acaba el combate o pasa `HOLD`.

El de la pantalla cambia cuando empieza el ataque, antes de que se vea el golpe y baje la barra. Por
eso una bajada de PS espera además a lo siguiente que enseñe el juego o, como mucho, `STRIKE`.

También quedan restos de combates anteriores: no cuentan hasta que se mueve algo a su lado.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, replace

from . import pkm89
from .pkm67 import Mon, level_of

USUAL = (-4, 2, 4)                  # desde la especie: experiencia, PS máximos y PS
AROUND_FIGHT, AROUND_TEAM = 0x4000, 0x8000
GROUP = 0xC000                      # fichas del mismo grupo: hasta 24, una detrás de otra
LAG = 0.6                           # s por detrás de los cálculos para ser el de la pantalla
MEMORY = 90.0                       # s que se recuerda un cálculo que aún no se ha visto
NEW_TURN = 4.0                      # s sin cálculos que separan un turno del siguiente
HOLD = 45.0                         # s que se guarda un cambio si no hay otra forma de saberlo
STRIKE = 6.0                        # s desde que empieza un ataque hasta que se ve caer al que lo recibe
NEXT = 3.0                          # s mínimos para que otro cambio sea ya de lo siguiente
KEEP = 8


@dataclass
class Facts:
    """Lo que se sabe de uno del equipo y sirve para reconocer su ficha."""
    exp: int
    species: int                    # el número que usa el juego
    top: int | None
    hp: int | None


@dataclass
class Card:
    ref: str
    shape: tuple[int, int, int]
    exp: int
    top: int
    hp: int
    alive: bool = False             # se ha movido: no es un resto de otro combate

    @property
    def says(self) -> tuple[int, int]:
        return self.hp, self.exp


@dataclass
class Group:
    """Un juego de fichas. Cada tanda de cálculos es un turno."""
    at: int
    turn: int = 0
    last: float = float("-inf")


@dataclass
class Held:
    """Un cambio ya calculado que quizá no se ha visto todavía."""
    group: Group
    turn: int
    when: float
    hp: int
    top: int
    exp: int
    sure: bool                      # ha cambiado ante nuestros ojos: no es un resto


def plausible(top: int, level: int) -> bool:
    """¿Pueden ser los PS máximos a ese nivel? Con Dinamax se doblan. Shedinja tiene 1."""
    return top == 1 or level + 10 < top <= 2 * ((2 * 255 + 31 + 63) * level // 100 + level + 10)


class Fight:
    def __init__(self, mem, kind, spots=(), screen=None):
        self.mem, self.kind = mem, kind
        self.screen = screen                              # dónde está el grupo de la pantalla, si se sabe
        self.spots = [int(x) for x in spots][:KEEP]       # distancia al principio del bloque
        self.shapes = [USUAL]
        self.cards: dict[int, Card] = {}
        self.shown: dict[str, tuple[float, int, int, int]] = {}      # cuándo, PS, máximos, experiencia
        self.groups: list[Group] = []
        self.held: dict[str, list[Held]] = {}
        self.coming: list[tuple[float, str, int, int, int]] = []     # golpes que se están enseñando
        self.started = False                              # acaba de empezar un combate
        self._said: dict[str, list[tuple[float, Group, tuple[int, int]]]] = {}
        self.log: list[str] = []
        self._watched: list[tuple[int, int]] = []

    def facts(self, m: Mon) -> Facts | None:
        d = pkm89.opened(m.raw, self.kind)
        if d is None:
            return None
        return Facts(struct.unpack_from("<I", d, 0x10)[0], struct.unpack_from("<H", d, 8)[0], m.max_hp, m.hp)

    @staticmethod
    def head(f: Facts) -> bytes:
        return struct.pack("<IH", f.exp, f.species) if f.exp else b""

    # --- reconocer una ficha
    def _values(self, data: bytes, at: int, shape) -> tuple[int, int, int] | None:
        """Experiencia, PS máximos y PS de la ficha cuya especie está en `at`."""
        if at + min(shape) < 0 or at + max(shape) + 4 > len(data):
            return None
        return (struct.unpack_from("<I", data, at + shape[0])[0],
                *(struct.unpack_from("<H", data, at + x)[0] for x in shape[1:]))

    def _fits(self, got, dex: int, exp: int) -> bool:
        if got is None:
            return False
        now, top, hp = got
        return exp <= now <= 1_640_000 and hp <= top and plausible(top, level_of(dex, now))

    def find(self, data: bytes, f: Facts, dex: int) -> list[tuple[int, tuple[int, int, int]]]:
        """Las fichas de uno en ese trozo: (dónde está la especie, forma)."""
        out, exp, who = [], struct.pack("<I", f.exp), struct.pack("<H", f.species)
        if not f.exp:
            return out
        i = data.find(exp)
        while i >= 0:
            for shape in self.shapes:
                at = i - shape[0]
                if data[at:at + 2] == who and at >= 0 and self._fits(self._values(data, at, shape), dex, f.exp):
                    out.append((at, shape))
                    break
            else:
                shape = self._other_shape(data, i, who, f)
                if shape:
                    self.shapes.append(shape)
                    self.log.append(f"combate: ficha con otra forma {shape}")
                    out.append((i - shape[0], shape))
            i = data.find(exp, i + 1)
        return out

    @staticmethod
    def _other_shape(data: bytes, i: int, who: bytes, f: Facts):
        """Mismos datos en otro orden: hace falta saber los PS y los máximos, y que sean distintos."""
        if not f.top or not f.hp or f.hp == f.top or i % 4:
            return None
        low = max(0, i - 32)
        near = data[low:i + 36]
        a = near.find(who)
        while a >= 0:
            for one, two in ((f.top, f.hp), (f.hp, f.top)):
                b = near.find(struct.pack("<HH", one, two))
                if b >= 0 and a % 2 == b % 2 and not a - 4 < b < a + 2:
                    first, second = b - a, b - a + 2
                    return (i - low - a, first, second) if one == f.top else (i - low - a, second, first)
            a = near.find(who, a + 1)
        return None

    # --- seguirlas
    def _regions(self, base: int, end: int, teams) -> list[tuple[int, int]]:
        parts = [(base + x - AROUND_FIGHT, base + x + AROUND_FIGHT) for x in self.spots]
        parts += [(base + at - AROUND_TEAM, base + at + 6 * stride + AROUND_TEAM) for at, stride in teams]
        out: list[list[int]] = []
        for a, b in sorted((max(base, a), min(end, b)) for a, b in parts):
            if a >= b:
                continue
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return [(a, b) for a, b in out]

    def look(self, base: int, end: int, teams, team: list[Mon], now: float):
        """Una lectura. `teams` son los sitios donde el juego tiene o ha tenido el equipo."""
        who = {m.ref: (m, f) for m in team if not m.egg and (f := self.facts(m))}
        regions = self._regions(base, end, teams)
        for at, c in list(self.cards.items()):
            self._follow(at, c, who, now, base)
        for a, b in regions:
            data = self.mem.read(a, b - a)
            seen = any(x <= a and b <= y for x, y in self._watched)
            for ref, (m, f) in who.items():
                for i, shape in self.find(data, f, m.dex):
                    if a + i not in self.cards:
                        self._new(a + i, ref, shape, self._values(data, i, shape), seen, m, now, base)
        self._watched = regions
        self._arrive(now, STRIKE)
        for ref in who:
            self._release(ref, now, base)

    def between(self, low: int, high: int) -> bool:
        """¿Hay fichas en ese trozo? Lo que esté mezclado con ellas va con los cálculos."""
        return any(low < x < high for x in self.cards)

    def _group(self, at: int) -> Group:
        for g in self.groups:
            if abs(at - g.at) < GROUP:
                return g
        self.groups.append(Group(at))
        return self.groups[-1]

    def _on_screen(self, g: Group, base: int) -> bool:
        return self.screen is not None and abs(g.at - base - self.screen) < GROUP

    def _new(self, at, ref, shape, got, born, m, now, base):
        self.started = self.started or born and not any(c.alive for c in self.cards.values())
        c = self.cards[at] = Card(ref, shape, *got, alive=born)
        # Si ha aparecido ahora, el combate empieza; si ya estaba, puede ser de otro
        if born and c.hp != m.hp:
            self._changed(at, c, now, base, sure=False, was=m.hp)
        if at - base not in self.spots:
            self.spots = [at - base, *self.spots][:KEEP]
            self.log.append(f"combate: ficha de {ref} en +{at - base:#x} ({c.hp}/{c.top}, "
                            f"{'nueva' if born else 'ya estaba'})")

    def _follow(self, at: int, c: Card, who, now: float, base: int):
        low = at + min(0, *c.shape)
        raw = self.mem.read(low, at + max(c.shape) + 4 - low)
        got = self._values(raw, at - low, c.shape) if raw else None
        m, f = who.get(c.ref, (None, None))
        if m is None or raw[at - low:at - low + 2] != struct.pack("<H", f.species) \
                or not self._fits(got, m.dex, min(c.exp, f.exp)):
            del self.cards[at]
            return
        if got == (c.exp, c.top, c.hp):
            return
        before = c.says
        c.exp, c.top, c.hp = got
        c.alive = True
        if c.says != before:
            self._changed(at, c, now, base, sure=True, was=before[0])
        for other, x in self.cards.items():         # las de sus compañeros son del mismo combate
            if not x.alive and abs(other - at) < GROUP:
                x.alive = True
                if x.hp != who[x.ref][0].hp:
                    self._changed(other, x, now, base, sure=False, was=who[x.ref][0].hp)

    def _changed(self, at: int, c: Card, now: float, base: int, sure: bool, was: int | None):
        g = self._group(at)
        if now - g.last > NEW_TURN:
            g.turn += 1
        g.last = now
        said = [x for x in self._said.get(c.ref, []) if now - x[0] < MEMORY]
        first = next((x for x in said if x[1] is not g and x[2] == c.says), None)
        # Un valor repetido (te curas y vuelves a los mismos PS) no es ir por detrás
        if first and any(x[1] is g and x[2] == c.says and x[0] <= first[0] for x in said):
            first = None
        if sure and first and now - first[0] >= LAG and not self._on_screen(g, base):
            self.screen = g.at - base
            self.log.append(f"combate: el grupo de la pantalla está en +{self.screen:#x}, "
                            f"{now - first[0]:.1f} s por detrás")
        self._said[c.ref] = [*said, (now, g, c.says)][-40:]
        self.log.append(f"combate: {c.ref} {c.hp}/{c.top} en +{at - base:#x}"
                        f"{' (pantalla)' if self._on_screen(g, base) else ''}")
        if self._on_screen(g, base):
            self._arrive(now, NEXT)
            if was is None or c.hp < was or any(x[1] == c.ref for x in self.coming):
                self.coming.append((now, c.ref, c.hp, c.top, c.exp))
            else:
                self.shown[c.ref] = now, c.hp, c.top, c.exp
            self.held.pop(c.ref, None)
        else:
            self.held.setdefault(c.ref, []).append(Held(g, g.turn, now, c.hp, c.top, c.exp, sure))

    def _arrive(self, now: float, wait: float):
        """Da por vistos los golpes que empezaron hace `wait` segundos o más."""
        while self.coming and now - self.coming[0][0] >= wait:
            when, ref, *what = self.coming.pop(0)
            self.shown[ref] = when, *what
            self.log.append(f"combate: {ref} {what[0]}/{what[1]} ya se ha visto, {now - when:.1f} s después")

    def _release(self, ref: str, now: float, base: int):
        """Da por visto lo que se guardó en un turno anterior."""
        # Si se ve la ficha de la pantalla, ella dirá cuándo. Solo se deja de esperar si está parada
        seen = any(c.ref == ref and c.alive and self._on_screen(self._group(a), base)
                   for a, c in self.cards.items())
        for h in list(self.held.get(ref, [])):
            if now - h.when < (2 * HOLD if seen else HOLD) and (seen or h.group.turn <= h.turn):
                break
            self.held[ref].remove(h)
            if not h.sure and any(c.ref == ref and c.alive and c.hp != h.hp for c in self.cards.values()):
                continue                                    # un resto y una ficha de verdad: manda la otra
            self.shown[ref] = h.when, h.hp, h.top, h.exp

    def tell(self, m: Mon, when: float) -> Mon:
        """El Pokémon con lo del combate, si es más nuevo que lo que ya se sabía de él."""
        said = self.shown.get(m.ref)
        if not said or said[0] <= when:
            return m
        return replace(m, hp=said[1], max_hp=said[2], level=max(m.level, level_of(m.dex, said[3])))
