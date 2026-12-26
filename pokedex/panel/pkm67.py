"""Pokémon y partidas de 3DS (sexta y séptima generación). Solo lee bytes: no abre ni escribe nada.

El mismo formato sirve para el archivo `main` de la partida y para la memoria del juego: cada
Pokémon va cifrado y con suma de control, así que uno mal leído se nota.
"""
from __future__ import annotations

import functools
import struct
from bisect import bisect_right
from dataclasses import dataclass, field

from . import games

STORED, PARTY = 0xE8, 0x104            # en una caja y en el equipo (con PS y nivel)
STATS = 0x16                           # lo que interesa de la parte del equipo
BOX_SLOTS = 30
_BLOCK = 56
# Orden en que van los cuatro bloques según la clave (el mismo desde la tercera generación)
_ORDER = ("ABCD ABDC ACBD ACDB ADBC ADCB BACD BADC BCAD BCDA BDAC BDCA "
          "CABD CADB CBAD CBDA CDAB CDBA DABC DACB DBAC DBCA DCAB DCBA").split()


@dataclass(frozen=True)
class Mon:
    ref: str                 # su constante de cifrado: no cambia ni al evolucionar
    dex: int
    nick: str                # vacío si no tiene mote
    level: int
    hp: int | None           # None en las cajas
    max_hp: int | None
    shiny: bool
    egg: bool
    place: str               # dónde se capturó
    owner: int               # número de su entrenador original
    raw: bytes = field(default=b"", compare=False, repr=False)      # tal como se leyó


@dataclass
class Snapshot:
    """Lo que se ha leído. Lo que no se sabe va a None: nunca se toma por «no hay»."""
    party: list[Mon]
    trainer: int | None = None
    boxes: list[Mon] | None = None
    done: dict[int, bool] | None = None        # gimnasio o prueba -> superado
    raw_party: dict[str, bytes] = field(default_factory=dict)     # para buscarlos en la memoria


@dataclass(frozen=True)
class Layout:
    size: int
    party: int
    box: int
    boxes: int
    trainer: int
    badges: int = 0          # sexta generación: un bit por medalla
    crystals: int = 0        # séptima: bolsillo de cristales Z
    crystal_slots: int = 0
    stamps: int = 0

    @property
    def gen(self) -> int:
        return 6 if self.badges else 7


_XY = Layout(0x65600, 0x14200, 0x22600, 31, 0x14000, badges=0x420C)
_AO = Layout(0x76000, 0x14200, 0x33000, 31, 0x14000, badges=0x420C)
_SM = Layout(0x6BE00, 0x1400, 0x4E00, 32, 0x1200, crystals=0xD68, crystal_slots=30, stamps=0x4008)
_UU = Layout(0x6CC00, 0x1600, 0x5200, 32, 0x1400, crystals=0xD70, crystal_slots=35, stamps=0x4408)
LAYOUTS = {"x": _XY, "y": _XY, "omegaruby": _AO, "alphasapphire": _AO,
           "sun": _SM, "moon": _SM, "ultrasun": _UU, "ultramoon": _UU}
_CHAMPION = 1 << 9           # sello de haber superado el recorrido insular (van desde el bit 4)
_Z_ITEM, _Z_HELD = 807, 776  # primer cristal Z: el de la mochila y el que lleva un Pokémon


# --- cifrado ----------------------------------------------------------------------------------
def _crypt(data: bytes, seed: int) -> bytes:
    out = bytearray(data)
    for i in range(0, len(out) - 1, 2):
        seed = (seed * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        out[i] ^= seed >> 16 & 0xFF
        out[i + 1] ^= seed >> 24
    return bytes(out)


def open_stored(raw: bytes) -> bytes | None:
    """Los 232 bytes de un Pokémon, descifrados (o tal cual, si el juego ya lo tenía abierto);
    None si ahí no hay uno."""
    if len(raw) < STORED:
        return None
    key, sanity, check = struct.unpack_from("<IHH", raw)
    if not key or sanity:
        return None
    if sum(struct.unpack("<112H", raw[8:STORED])) & 0xFFFF == check and any(raw[8:STORED]):
        return raw[:STORED]
    body = _crypt(raw[8:STORED], key)
    if sum(struct.unpack("<112H", body)) & 0xFFFF != check:
        return None
    order = _ORDER[(key >> 13 & 31) % 24]
    return raw[:8] + b"".join(body[(i := order.index(c)) * _BLOCK:(i + 1) * _BLOCK] for c in "ABCD")


def open_stats(raw: bytes, key: int, level: int) -> tuple[int, int] | None:
    """(PS, PS máximos) de la parte del equipo. No lleva suma de control: se comprueba que
    cuadre con el nivel que sale de la experiencia."""
    if len(raw) < STATS:
        return None
    for d in (_crypt(raw[:STATS], key), raw):
        hp, top = struct.unpack_from("<HH", d, 8)
        if d[4] == level and hp <= top and 1 <= top <= 999 and all(struct.unpack_from("<5H", d, 12)):
            return hp, top
    return None


# --- nivel ------------------------------------------------------------------------------------
def _need(n: int, curve: int) -> int:
    """Experiencia para llegar al nivel n en cada una de las seis curvas."""
    c = n ** 3
    if n < 2:
        return 0
    if curve == 0:
        return c
    if curve == 1:
        return (c * (100 - n) // 50 if n < 50 else c * (150 - n) // 100 if n < 68
                else c * ((1911 - 10 * n) // 3) // 500 if n < 98 else c * (160 - n) // 100)
    if curve == 2:
        return (c * ((n + 1) // 3 + 24) // 50 if n < 15 else c * (n + 14) // 50 if n < 36
                else c * (n // 2 + 32) // 50)
    if curve == 3:
        return 6 * c // 5 - 15 * n * n + 100 * n - 140
    return 4 * c // 5 if curve == 4 else 5 * c // 4


@functools.cache
def _curve(curve: int) -> tuple[int, ...]:
    return tuple(_need(n, curve) for n in range(1, 101))


def level_of(dex: int, exp: int) -> int:
    growth = games.growth()
    return max(1, bisect_right(_curve(int(growth[dex]) if dex < len(growth) else 0), exp))


# --- un Pokémon -------------------------------------------------------------------------------
def text(raw: bytes) -> str:
    out = raw[:len(raw) // 2 * 2].decode("utf-16-le", "replace").split("\0")[0]
    # Los símbolos propios de la consola (♂, ♀…) van en la zona privada de Unicode
    out = out.replace("\ue08e", "♂").replace("\ue08f", "♀")
    return "".join(c for c in out if c.isprintable() and not "\ue000" <= c <= "\uf8ff")


def mon(raw: bytes, stats: bytes = b"", gen: int = 7) -> Mon | None:
    """`stats`: la parte del equipo, aún cifrada."""
    d = open_stored(raw)
    if d is None:
        return None
    key, dex = struct.unpack_from("<I", d)[0], struct.unpack_from("<H", d, 8)[0]
    if not 0 < dex <= (721 if gen == 6 else 807):
        return None
    owner, exp = struct.unpack_from("<II", d, 0x0C)
    pid, ivs = struct.unpack_from("<I", d, 0x18)[0], struct.unpack_from("<I", d, 0x74)[0]
    level = level_of(dex, exp)
    hp = open_stats(stats, key, level) if stats else None
    shine = pid >> 16 ^ pid & 0xFFFF ^ owner >> 16 ^ owner & 0xFFFF
    return Mon(ref=f"{key:08X}", dex=dex, nick=text(d[0x40:0x58]) if ivs >> 31 else "", level=level,
               hp=hp[0] if hp else None, max_hp=hp[1] if hp else None, shiny=shine < 16,
               egg=bool(ivs >> 30 & 1), place=games.place(gen, struct.unpack_from("<H", d, 0xDA)[0]),
               owner=owner, raw=raw[:STORED])


# --- la partida guardada ------------------------------------------------------------------------
def read_save(data: bytes, key: str) -> Snapshot | None:
    """Lo que dice una copia de `main`; None si no es una partida de ese juego."""
    lay = LAYOUTS.get(key)
    if lay is None or len(data) != lay.size:
        return None
    snap = Snapshot([], trainer=struct.unpack_from("<I", data, lay.trainer)[0])
    for i in range(6):
        at = lay.party + i * PARTY
        m = mon(data[at:at + STORED], data[at + STORED:at + PARTY], lay.gen)
        if m is None:
            break
        snap.party.append(m)
        snap.raw_party[m.ref] = data[at:at + PARTY]
    if not snap.party:
        return None                              # partida sin empezar, o a medio escribir
    slots = (lay.box + i * STORED for i in range(lay.boxes * BOX_SLOTS))
    snap.boxes = [m for at in slots if (m := mon(data[at:at + STORED], gen=lay.gen))]
    snap.done = progress(data, lay, games.gyms(key))
    return snap


def progress(data: bytes, lay: Layout, gyms: list[dict]) -> dict[int, bool]:
    """Medallas (sexta) o pruebas (séptima: se sabe por el cristal Z que da cada una)."""
    if lay.badges:
        return {i: bool(data[lay.badges] >> i & 1) for i in range(8)}
    have = set()
    for i in range(lay.crystal_slots):
        entry = struct.unpack_from("<I", data, lay.crystals + 4 * i)[0]
        item = entry & 0x3FF
        if entry >> 10 & 0x3FF:
            have |= {item - first for first in (_Z_ITEM, _Z_HELD) if 0 <= item - first < 18}
    out = {i: g["cristal"] in have for i, g in enumerate(gyms) if "cristal" in g}
    champion = bool(struct.unpack_from("<I", data, lay.stamps)[0] & _CHAMPION)
    out.update({i: champion for i, g in enumerate(gyms) if g.get("tipo") == "liga"})
    return out
