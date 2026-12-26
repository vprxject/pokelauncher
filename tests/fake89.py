"""Partidas y memoria de Switch de mentira para las pruebas.

En tests/data/panel solo están los trozos que lee el panel, sacados de partidas hechas con
PKHeX.Core con tres Pokémon inventados. `save` los vuelve a montar en un archivo entero.
"""
import functools
import gzip
import hashlib
import json
import struct
from pathlib import Path

from pokedex.panel import games, pkm89 as P
from pokedex.panel.pkm67 import _curve, level_of

DATA = Path(__file__).parent / "data" / "panel"
FILES = {"shield": "swsh", "letsgopikachu": "gg", "brilliantdiamond": "bs", "legendsarceus": "la", "scarlet": "sv"}


@functools.cache
def save(key: str) -> bytes:
    raw = gzip.decompress((DATA / f"{FILES[key]}.gz").read_bytes())
    return raw if P.GAMES[key].size else pack({int(k): (size, bytes.fromhex(v))
                                               for k, (size, v) in json.loads(raw).items()})


def pack(found: dict[int, tuple[int, bytes]]) -> bytes:
    """Un `main` con esos bloques: clave -> (tamaño, principio). Tamaño 0: un sí (2) o no (1)."""
    out = b""
    for key, (size, start) in found.items():
        body = struct.pack("<BI", P._OBJECT, size) + start.ljust(size, b"\0") if size else start[:1]
        out += struct.pack("<I", key) + P._uncover(body, key, 0)
    out = out.ljust(1024, b"\0") if len(out) < 1024 else out
    pad = (P._PAD * (len(out) // len(P._PAD) + 1))[:len(out)]
    body = bytes(a ^ b for a, b in zip(out, pad))
    return body + hashlib.sha256(P._INTRO + body + P._OUTRO).digest()


def change(raw: bytes, k: P.Kind, *, level=None, hp=None, dex=None, ref=None) -> bytes:
    """Un Pokémon del equipo, cifrado, con otros datos."""
    d = bytearray(P.opened(raw, k))
    if ref:
        struct.pack_into("<I", d, 0, ref)
    if dex:
        struct.pack_into("<H", d, 8, dex)
    dex = struct.unpack_from("<H", d, 8)[0]
    dex = games.national9(dex) if k is P.EP else dex
    if level:
        struct.pack_into("<I", d, 0x10, _curve(int(games.growth()[dex]))[level - 1])
    d[k.stored + k.level] = level_of(dex, struct.unpack_from("<I", d, 0x10)[0])
    if hp is not None:
        struct.pack_into("<H", d, k.hp, hp)
    key, n = struct.unpack_from("<I", d)[0], k.block
    parts = {c: d[8 + i * n:8 + (i + 1) * n] for i, c in enumerate("ABCD")}
    body = b"".join(parts[c] for c in P._ORDER[(key >> 13 & 31) % 24])
    check = sum(struct.unpack(f"<{len(body) // 2}H", body)) & 0xFFFF
    return struct.pack("<IHH", key, 0, check) + P._crypt(body, key) + P._crypt(bytes(d[k.stored:]), key)
