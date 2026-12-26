"""Partidas y memoria de 3DS de mentira para las pruebas.

Las partidas de tests/data/panel están vacías salvo tres Pokémon inventados; las hizo PKHeX.Core,
así que sirven para comprobar que aquí se lee lo mismo que lee él.
"""
import gzip
import struct
from pathlib import Path

from pokedex.panel import pkm67 as P

DATA = Path(__file__).parent / "data" / "panel"


def save(key: str) -> bytes:
    return gzip.decompress((DATA / f"{key}.gz").read_bytes())


def _close(d: bytes) -> bytes:
    key = struct.unpack_from("<I", d)[0]
    parts = {c: d[8 + i * 56:8 + (i + 1) * 56] for i, c in enumerate("ABCD")}
    body = b"".join(parts[c] for c in P._ORDER[(key >> 13 & 31) % 24])
    check = sum(struct.unpack("<112H", d[8:P.STORED])) & 0xFFFF
    return struct.pack("<IHH", key, 0, check) + P._crypt(body, key)


def change(raw: bytes, *, level=None, hp=None, dex=None, ref=None, place=None, owner=None) -> bytes:
    """Un Pokémon del equipo (260 bytes, cifrado) con otros datos."""
    d = bytearray(P.open_stored(raw))
    old = struct.unpack_from("<I", d)[0]
    stats = bytearray(P._crypt(raw[P.STORED:P.PARTY], old))
    if dex:
        struct.pack_into("<H", d, 8, dex)
    dex = struct.unpack_from("<H", d, 8)[0]
    if level:
        struct.pack_into("<I", d, 0x10, P._curve(int(P.games.growth()[dex]))[level - 1])
    stats[4] = P.level_of(dex, struct.unpack_from("<I", d, 0x10)[0])
    if hp is not None:
        struct.pack_into("<H", stats, 8, hp)
    if ref:
        struct.pack_into("<I", d, 0, ref)
    if place:
        struct.pack_into("<H", d, 0xDA, place)
    if owner:
        struct.pack_into("<I", d, 0x0C, owner)
    return _close(bytes(d)) + P._crypt(bytes(stats), struct.unpack_from("<I", d)[0])


def team(data: bytes, key: str) -> list[bytes]:
    at = P.LAYOUTS[key].party
    return [data[at + i * P.PARTY:at + (i + 1) * P.PARTY] for i in range(3)]


def in_ram(mons: list[bytes], stride=484, stats=344) -> bytes:
    """El equipo como lo tiene el juego: con hueco entre los datos y los PS."""
    out = bytearray(6 * stride)
    for i, m in enumerate(mons):
        out[i * stride:i * stride + P.STORED] = m[:P.STORED]
        out[i * stride + stats:i * stride + stats + P.PARTY - P.STORED] = m[P.STORED:]
    return bytes(out)


def with_team(data: bytes, key: str, mons: list[bytes]) -> bytes:
    at, out = P.LAYOUTS[key].party, bytearray(data)
    out[at:at + 6 * P.PARTY] = b"".join(mons).ljust(6 * P.PARTY, b"\0")
    return bytes(out)
