"""Pokémon y partidas de Switch (de Let's Go a Escarlata y Púrpura). Solo lee bytes.

Cada juego guarda sus Pokémon a su manera, pero todos van cifrados igual que en 3DS y con suma de
control. Las partidas de Espada y Escudo, Arceus y Escarlata y Púrpura son una lista de bloques,
cada uno con su clave; las de Let's Go y las de Diamante y Perla van seguidas.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import games
from .pkm67 import _ORDER, Mon, Snapshot, _crypt, level_of, text

BOX_SLOTS = 30


# --- un Pokémon -------------------------------------------------------------------------------
@dataclass(frozen=True)
class Kind:
    """Cómo es un Pokémon en cada juego: tamaños y dónde está cada dato."""
    places: str
    last: int                # el último de la Pokédex que puede salir
    stored: int = 0x148      # sin nivel ni PS máximos
    party: int = 0x158       # con ellos
    nick: int = 0x58
    pid: int = 0x1C
    ivs: int = 0x8C
    met: int = 0x122
    ball: int = 0x124        # con qué se capturó: un salvaje no la tiene
    hp: int = 0x8A           # PS que tiene; a partir de `stored`, en los de Let's Go
    level: int = 0           # dentro de la parte del equipo
    top: int = 2             # PS máximos, ahí mismo; detrás van las otras cinco características

    @property
    def block(self) -> int:
        return (self.stored - 8) // 4


GG = Kind("gg", 809, stored=0xE8, party=0x104, nick=0x40, pid=0x18, ivs=0x74, met=0xDA, ball=0xDC, hp=0xF0,
          level=4, top=10)
EB = Kind("8", 898)
BD = Kind("8b", 493)
LA = Kind("8a", 905, stored=0x168, party=0x178, nick=0x60, ivs=0x94, met=0x13A, ball=0x137, hp=0x92)
EP = Kind("9", 1025)


def opened(raw: bytes, k: Kind) -> bytes | None:
    """Los bytes de un Pokémon descifrados, con su parte del equipo si la trae. None si ahí no
    hay uno."""
    if len(raw) < k.stored:
        return None
    key, sanity, check = struct.unpack_from("<IHH", raw)
    if not key or sanity:
        return None
    count = f"<{(k.stored - 8) // 2}H"
    if sum(struct.unpack_from(count, raw, 8)) & 0xFFFF == check and any(raw[8:k.stored]):
        return raw[:k.party]                                   # el juego ya lo tenía abierto
    body = _crypt(raw[8:k.stored], key)
    if sum(struct.unpack(count, body)) & 0xFFFF != check:
        return None
    order, n = _ORDER[(key >> 13 & 31) % 24], k.block
    return raw[:8] + b"".join(body[(i := order.index(c)) * n:(i + 1) * n] for c in "ABCD") \
        + _crypt(raw[k.stored:k.party], key)


def ref_of(raw: bytes) -> str:
    return f"{struct.unpack_from('<I', raw)[0]:08X}"


def mon(raw: bytes, k: Kind) -> Mon | None:
    d = opened(raw, k)
    if d is None:
        return None
    dex = struct.unpack_from("<H", d, 8)[0]
    if k is EP:
        dex = games.national9(dex)
    if not 0 < dex <= k.last:
        return None
    owner, exp = struct.unpack_from("<II", d, 0x0C)
    pid, ivs = struct.unpack_from("<I", d, k.pid)[0], struct.unpack_from("<I", d, k.ivs)[0]
    level, hp = level_of(dex, exp), None
    if len(d) >= k.party:                    # no lleva suma de control: tiene que cuadrar
        now, top = struct.unpack_from("<H", d, k.hp)[0], struct.unpack_from("<H", d, k.stored + k.top)[0]
        if d[k.stored + k.level] == level and now <= top and 1 <= top <= 999 \
                and all(struct.unpack_from("<5H", d, k.stored + k.top + 2)):
            hp = now, top
    shine = pid >> 16 ^ pid & 0xFFFF ^ owner >> 16 ^ owner & 0xFFFF
    return Mon(ref=ref_of(d), dex=dex, nick=text(d[k.nick:k.nick + 26]) if ivs >> 31 else "",
               level=level, hp=hp[0] if hp else None, max_hp=hp[1] if hp else None, shiny=shine < 16,
               egg=bool(ivs >> 30 & 1), place=games.place(k.places, struct.unpack_from("<H", d, k.met)[0]),
               owner=owner, raw=raw)


# --- partidas por bloques -----------------------------------------------------------------------
_PAD = bytes.fromhex(
    "a092d10607db32a1ae01f5c51e844fe353ca37f4a7b04da018b7c297da5f532b75fa4816f8d48a6f6105f4e2fd04"
    "b5a30ffc4492cb32e61bb9b12e01b0565336d2d1503dde5b2e0e52fddf2f7bca6350a4675d2317c052e1a6307c2b"
    "b670365b2a276933f5637b363f269ba3ed7a5300a448b3509e14a052de7e102b1b776e")
_INTRO = bytes.fromhex(
    "9ec99cd70ed33c44fb9303dceb39b42a1947e9634ba2334416bf82a2ba6355b63d9df24b5f7b6ab2621dc21b68e5"
    "c8b53a059000e8a8103de2ecf00cb2ed4f6d")
_OUTRO = bytes.fromhex(
    "d6c01c598bc8b8cb46e153fc828c757513e045df32693c75f059f8d9a25fb217e08052dbea8973997579afcb2e80"
    "07e6f126e0030ae66ff641bf7e59c2ae55fd")
_SIZE = {1: 0, 2: 0, 3: 0, 8: 1, 9: 2, 10: 4, 11: 8, 12: 1, 13: 2, 14: 4, 15: 8, 16: 4, 17: 8}
_OBJECT, _ARRAY = 4, 5


def _stream(key: int):
    """La ristra de números que tapa un bloque, de cuatro en cuatro bytes."""
    def step(s: int) -> int:
        s ^= s << 2 & 0xFFFFFFFF
        s ^= s >> 15
        return s ^ s << 13 & 0xFFFFFFFF
    for _ in range(bin(key).count("1")):
        key = step(key)
    while True:
        yield key
        key = step(key)


def _uncover(data: bytes, key: int, skip: int) -> bytes:
    n = skip + len(data)
    pad = b"".join(x.to_bytes(4, "little") for x, _ in zip(_stream(key), range(-(-n // 4))))[skip:n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(pad, "little")).to_bytes(len(data), "little")


def blocks(save: bytes, want: set[int]) -> dict[int, bytes] | None:
    """Los bloques pedidos (los de sí o no, con un 1 o un 2). None si el archivo no está entero."""
    if len(save) < 1024:
        return None
    body = save[:-32]
    if hashlib.sha256(_INTRO + body + _OUTRO).digest() != save[-32:]:
        return None
    n = len(body)
    pad = (_PAD * (n // len(_PAD) + 1))[:n]
    data = (int.from_bytes(body, "little") ^ int.from_bytes(pad, "little")).to_bytes(n, "little")
    out, at = {}, 0
    while at + 5 <= n:
        key = struct.unpack_from("<I", data, at)[0]
        head = _uncover(data[at + 4:at + 14], key, 0)
        kind, skip = head[0], 1
        if kind == _OBJECT:
            size, skip = struct.unpack_from("<I", head, 1)[0], 5
        elif kind == _ARRAY:
            size, skip = struct.unpack_from("<I", head, 1)[0] * max(1, _SIZE.get(head[5], 1)), 6
        elif kind in _SIZE:
            size = _SIZE[kind]
        else:
            return None
        start = at + 4 + skip
        if start + size > n:
            return None
        if key in want:
            out[key] = _uncover(data[start:start + size], key, skip) if size else bytes([kind])
        at = start + size
    return out


def trainer_at(raw: bytes, i: int, code: int) -> int | None:
    """El número de entrenador si en `i` están los datos del jugador de Espada o Escudo."""
    if i < 0 or i + 0x110 > len(raw) or raw[i + 164] != code or raw[i + 165] > 1 \
            or not 1 <= raw[i + 167] <= 10:                      # juego, aspecto e idioma
        return None
    name = struct.unpack_from("<13H", raw, i + 0xB0)
    if 0 not in name[1:] or any(c < 32 for c in name[:name.index(0)]) or not name[0]:
        return None
    return struct.unpack_from("<I", raw, i + 160)[0] or None


# --- cada juego ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Game:
    kind: Kind
    code: int                          # el número que lleva la partida por dentro
    trainer: tuple[int, int, int]      # bloque o sitio, distancia al número de entrenador y al juego
    party: int
    box: int
    boxes: int
    slot: int                          # lo que ocupa un hueco de una caja
    spot: tuple[int, int] | None = None      # equipo y cajas en la memoria: solo una pista
    fight: tuple[int, ...] = ()        # fichas de un combate: otra pista
    slots: tuple[int, int] | None = None     # el equipo de verdad (sitio y salto): otra pista
    who: int = 0                       # los datos del entrenador en la memoria: otra pista
    facts: dict[str, int] = field(default_factory=dict, hash=False)
    file: str = "main"
    size: tuple[int, ...] = ()         # las que no van por bloques se reconocen por el tamaño


def _eb(code):
    return Game(EB, code, (0xF25C070E, 160, 164), 0x2985FE5D, 0x0D66012C, 32, 0x158,
                spot=(0x450C68B0, 0x45075880),
                fight=(0x8FE9D5E0, 0x8FEB5EF0), slots=(0x4C4296C0, 0x290), who=0x45068F18,
                facts={"medallas": 0x1B882B09, "salón": 0xE2F6E456, "tarjeta": 0x874DA6FA})


# «Gimnasio superado», uno por bloque: bicho, planta, eléctrico, agua, normal, fantasma, psíquico, hielo
_EP_GYMS = (0x8485AC3A, 0x26216312, 0x815F4601, 0x16452421,
            0x9457390D, 0x1C5C88A5, 0xD0249A05, 0x0A9299BC)


def _ep(code):
    return Game(EP, code, (0xE3E89BD1, 0, 4), 0x3AA1A9AD, 0x0D66012C, 32, 0x158,
                facts={**{f"gimnasio{i}": k for i, k in enumerate(_EP_GYMS)}, "liga": 0x92CE2CF6})


def _bd(code):
    return Game(BD, code, (0x79BB4, 28, 43), 0x14098, 0x14EF4, 40, 0x158,
                file="SaveData.bin", size=(0xE9828, 0xEDC20, 0xEED8C, 0xEF0A4), facts={"sistema": 4 + 18000})


def _gg(code):
    return Game(GG, code, (0x1000, 0, 4), 0x5A00, 0x5C00, 34, 0x104, file="savedata.bin", size=(0x100000,),
                facts={"sistema": 0x1200 + 4000})


GAMES = {"letsgopikachu": _gg(42), "letsgoeevee": _gg(43), "sword": _eb(44), "shield": _eb(45),
         "legendsarceus": Game(LA, 47, (0xF25C070E, 16, 20), 0x2985FE5D, 0x47E1CEAB, 32, 0x168),
         "brilliantdiamond": _bd(48), "shiningpearl": _bd(49), "scarlet": _ep(50), "violet": _ep(51)}


@dataclass
class Save:
    """Una partida ya abierta: los trozos que interesan, para no volver a descifrarla."""
    party: bytes = b""                 # los del equipo, uno detrás de otro
    count: int = 0                     # cuántos son, si la partida lo dice justo detrás
    box: bytes = b""
    facts: dict[str, bytes] = field(default_factory=dict)


def open_save(data: bytes, key: str) -> tuple[Save, int] | None:
    """(partida, número de entrenador); None si no es una partida entera de ese juego."""
    g = GAMES[key]
    if g.size:
        if len(data) not in g.size:
            return None
        who, at_id, at_code = g.trainer
        code = data[who + at_code]
        if (code + 48 if g.kind is BD else code) != g.code:
            return None
        s = Save(box=data[g.box:g.box + g.boxes * BOX_SLOTS * g.slot])
        if g.kind is GG:                                 # el equipo son números de hueco
            at = [i * g.slot for i in struct.unpack_from("<6H", data, g.party) if i < 1000]
            s.party = b"".join(s.box[i:i + g.slot] for i in at)
        else:
            s.party = data[g.party:g.party + 6 * g.kind.party]
        s.facts = {n: data[i:i + 4000] for n, i in g.facts.items()}
        return s, struct.unpack_from("<I", data, who + at_id)[0]
    who, at_id, at_code = g.trainer
    got = blocks(data, {who, g.party, g.box, *g.facts.values()})
    if not got or any(b not in got for b in (who, g.party, g.box)) or got[who][at_code] != g.code:
        return None
    party = got[g.party]
    count = party[6 * g.kind.party]
    return Save(party[:min(count, 6) * g.kind.party], count, got[g.box],
                {n: got[b] for n, b in g.facts.items() if b in got}), \
        struct.unpack_from("<I", got[who], at_id)[0]


def read_save(data: bytes, key: str) -> tuple[Snapshot, Save] | None:
    found = open_save(data, key)
    if found is None:
        return None
    save, trainer = found
    g, snap = GAMES[key], Snapshot([], trainer=trainer)
    for i in range(0, len(save.party), g.kind.party):
        m = mon(save.party[i:i + g.kind.party], g.kind)
        if m is None:
            break
        snap.party.append(m)
    if not snap.party:
        return None                                      # partida sin empezar
    here = {m.ref for m in snap.party}
    snap.boxes = [m for m in in_boxes(save.box, g) if m.ref not in here]
    snap.done = progress(save.facts, key)
    return snap, save


def badges(value: int) -> int:
    """Medallas de Espada y Escudo, de la primera a la última. No está claro si el juego guarda
    cuántas son o una señal por cada una: con 3 y 7 valdrían las dos cosas y se toma la corta."""
    if value & value + 1 == 0:                   # 1, 3, 7, 15…: todas seguidas
        return min(8, bin(value).count("1"))
    return value if value <= 8 else bin(value & 0xFF).count("1")


def _champion(facts: dict[str, bytes]) -> bool:
    """Espada y Escudo guardan cuándo entraste en el Hall de la Fama, pero al empezar la partida
    ponen ahí la fecha de ese momento. Solo cuenta si es de bastante después del día en que empezaste."""
    fame, card = facts.get("salón", b""), facts.get("tarjeta", b"")
    if len(fame) < 8 or len(card) < 372:
        return False
    try:
        began = datetime(*struct.unpack_from("<HBB", card, 368), tzinfo=timezone.utc).timestamp()
    except ValueError:
        return False
    return struct.unpack_from("<q", fame)[0] - began >= 3 * 86400       # con margen por la hora de cada país


def progress(facts: dict[str, bytes], key: str) -> dict[int, bool] | None:
    """Gimnasio -> superado. La liga va la última y nunca sale sin todas las medallas. Lo que no se
    sabe no se pone."""
    done = _progress(facts, key)
    if done and done.get(8) and not all(done.get(i) for i in range(8)):
        done[8] = False
    return done


def _progress(facts: dict[str, bytes], key: str) -> dict[int, bool] | None:
    kind = GAMES[key].kind
    if kind is EB and facts.get("medallas"):
        n = badges(facts["medallas"][0])
        out = {i: i < n for i in range(8)}
        if n < 8:
            out[8] = False
        elif _champion(facts):
            out[8] = True                    # si no está claro, se marca a mano
        return out
    if kind is EP:                               # un bloque de sí (2) o no (1) por gimnasio
        got = [facts.get(n) for n in (*(f"gimnasio{i}" for i in range(8)), "liga")]
        return {i: b[0] == 2 for i, b in enumerate(got) if b} or None
    data = facts.get("sistema", b"")
    if kind is BD:
        order = (*range(124, 132), 5)
        return {i: data[4 * f] == 1 for i, f in enumerate(order)}
    if kind is GG:
        order = (*range(140, 148), 128)
        return {i: bool(data[f >> 3] >> (f & 7) & 1) for i, f in enumerate(order)}
    return None


def in_boxes(raw: bytes, g: Game) -> list[Mon]:
    return [m for i in range(0, len(raw) - g.slot + 1, g.slot)
            if any(raw[i:i + 4]) and (m := mon(raw[i:i + g.slot], g.kind))]
