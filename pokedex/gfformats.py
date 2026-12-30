"""Formatos de archivo de Espada/Escudo: GFPAK (LZ4) y FlatBuffers.

Descripción de los formatos: proyecto pkNX (Kaphotics, GPL-3.0).
"""
from __future__ import annotations

import struct


# --- LZ4 (bloque) -----------------------------------------------------------------------------
def lz4_decode(src: bytes, size: int) -> bytes:
    out = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | src[i + 1] << 8
        i += 2
        length = token & 15
        if length == 15:
            while True:
                b = src[i]
                i += 1
                length += b
                if b != 255:
                    break
        length += 4
        start = len(out) - off
        if off == 0 or start < 0:
            raise ValueError("LZ4 dañado")
        if off >= length:
            out += out[start:start + length]
        else:
            piece = bytes(out[start:])
            out += (piece * (length // off + 1))[:length]
    if len(out) != size:
        raise ValueError(f"LZ4: salen {len(out)} bytes y se esperaban {size}")
    return bytes(out)


def lz4_store(data: bytes) -> bytes:
    """Bloque LZ4 válido solo con literales: no comprime, pero lo lee cualquier lector."""
    n = len(data)
    if n < 15:
        return bytes([n << 4]) + data
    rest = n - 15
    return b"\xf0" + b"\xff" * (rest // 255) + bytes([rest % 255]) + data


def fnv1a(text: str) -> int:
    h = 0xCBF29CE484222645
    for c in text.encode():
        h = ((h ^ c) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


# --- GFPAK --------------------------------------------------------------------------------------
class GFPack:
    MAGIC = b"GFLXPACK"

    def __init__(self, data: bytes):
        if data[:8] != self.MAGIC:
            raise ValueError("No es un GFPAK")
        self.data = data
        self.nfiles, nfolders = struct.unpack_from("<ii", data, 0x10)
        self.table, _paths = struct.unpack_from("<qq", data, 0x18)
        folders = struct.unpack_from(f"<{nfolders}q", data, 0x28)
        self.names: dict[int, int] = {}
        for pos in folders:
            count = struct.unpack_from("<i", data, pos + 8)[0]
            for k in range(count):
                name, index = struct.unpack_from("<Qi", data, pos + 0x10 + k * 0x10)
                self.names.setdefault(name, index)
        self.changed: dict[int, bytes] = {}

    def _entry(self, i: int):
        # nivel u16, tipo u8, -, tamaño, comprimido, relleno, posición, -
        return struct.unpack_from("<HBxiiIiI", self.data, self.table + i * 0x18)

    def table_names(self, name: str) -> list[str]:
        """Los nombres de una tabla AHTB (hash, longitud y texto acabado en cero)."""
        data = self.read(name)
        if data[:4] != b"AHTB":
            raise ValueError(f"{name} no es una tabla de nombres")
        out, pos = [], 8
        for _ in range(struct.unpack_from("<i", data, 4)[0]):
            size = struct.unpack_from("<H", data, pos + 8)[0]
            out.append(data[pos + 10:pos + 10 + size - 1].decode("utf-8"))
            pos += 10 + size
        return out

    def index(self, name: str) -> int:
        try:
            return self.names[fnv1a(name)]
        except KeyError:
            raise KeyError(f"No está {name} en el archivo") from None

    def __contains__(self, name: str) -> bool:
        return fnv1a(name) in self.names

    def read(self, name: str) -> bytes:
        i = self.index(name)
        if i in self.changed:
            return self.changed[i]
        _lv, kind, size, packed, _pad, off, _un = self._entry(i)
        raw = self.data[off:off + packed]
        if kind == 0:
            return raw
        if kind == 2:
            return lz4_decode(raw, size)
        raise ValueError(f"Compresión {kind} no soportada")

    def write(self, name: str, data: bytes):
        self.changed[self.index(name)] = bytes(data)

    def build(self) -> bytes:
        """El mismo archivo con los cambios. Lo que no se ha tocado se copia tal cual."""
        entries = [self._entry(i) for i in range(self.nfiles)]
        out = bytearray(self.data[:self.table + self.nfiles * 0x18])
        for i, (lv, kind, size, packed, pad, off, un) in enumerate(entries):
            raw = self.data[off:off + packed]
            if i in self.changed:
                new = self.changed[i]
                size = len(new)
                raw = lz4_store(new) if kind == 2 else new
            while len(out) % 0x10:
                out.append(0)
            struct.pack_into("<HBxiiIiI", out, self.table + i * 0x18, lv, kind, size, len(raw),
                             pad, len(out), un)
            out += raw
        while len(out) % 0x10:
            out.append(0)
        return bytes(out)


# --- FlatBuffers ----------------------------------------------------------------------------------
class Flat:
    """Lee y modifica un FlatBuffer sin rehacerlo entero.

    Los campos con su valor por defecto no se guardan en el archivo, así que no siempre se
    pueden cambiar en el sitio: entonces se escribe una copia de esa tabla al final y se apunta
    a ella (`put` lo hace solo si se le da la forma de la tabla).
    """

    def __init__(self, data: bytes):
        self.b = bytearray(data)

    def u32(self, pos: int) -> int:
        return struct.unpack_from("<I", self.b, pos)[0]

    def deref(self, pos: int) -> int:
        return pos + self.u32(pos)

    def root(self) -> int:
        return self.deref(0)

    def slot(self, table: int, field: int) -> int:
        """Posición del campo, o 0 si no está guardado."""
        vt = table - struct.unpack_from("<i", self.b, table)[0]
        if 4 + field * 2 >= struct.unpack_from("<H", self.b, vt)[0]:
            return 0
        off = struct.unpack_from("<H", self.b, vt + 4 + field * 2)[0]
        return table + off if off else 0

    def get(self, table: int, field: int, fmt: str, default=0):
        pos = self.slot(table, field)
        return struct.unpack_from("<" + fmt, self.b, pos)[0] if pos else default

    def set(self, table: int, field: int, fmt: str, value) -> bool:
        pos = self.slot(table, field)
        if pos:
            struct.pack_into("<" + fmt, self.b, pos, value)
            return True
        return value == 0

    def child(self, table: int, field: int) -> int:
        pos = self.slot(table, field)
        return self.deref(pos) if pos else 0

    def vector(self, table: int, field: int) -> tuple[int, int]:
        """(posición del primer elemento, cuántos)."""
        pos = self.slot(table, field)
        if not pos:
            return 0, 0
        vec = self.deref(pos)
        return vec + 4, self.u32(vec)

    def refs(self, table: int, field: int) -> list[int]:
        """Posiciones de los punteros de un vector de tablas (usa deref para la tabla)."""
        start, n = self.vector(table, field)
        return [start + i * 4 for i in range(n)]

    def put(self, ref: int, shape: str, values: dict[int, int]):
        """Cambia campos de la tabla a la que apunta `ref`. `shape` tiene una letra de struct
        por campo («V» = vector de uint32)."""
        table = self.deref(ref)
        if all(self.slot(table, f) or v == 0 for f, v in values.items()):
            for f, v in values.items():
                self.set(table, f, shape[f], v)
            return
        now = {}
        for f, fmt in enumerate(shape):
            if fmt == "V":
                start, n = self.vector(table, f)
                now[f] = list(struct.unpack_from(f"<{n}I", self.b, start)) if start else None
            else:
                now[f] = values.get(f, self.get(table, f, fmt))
        # Tabla nueva al final: vtable, tabla (campos de mayor a menor) y vectores
        while len(self.b) % 8:
            self.b.append(0)
        size = {f: 4 if fmt == "V" else struct.calcsize(fmt) for f, fmt in enumerate(shape)}
        used = [f for f in size if now[f] is not None]
        offs, at = {}, 4
        for f in sorted(used, key=lambda k: -size[k]):
            at = (at + size[f] - 1) // size[f] * size[f]
            offs[f] = at
            at += size[f]
        vt = len(self.b)
        vtlen = 4 + 2 * len(shape)
        self.b += struct.pack("<HH", vtlen, at)
        self.b += b"".join(struct.pack("<H", offs.get(f, 0)) for f in range(len(shape)))
        while len(self.b) % 8:
            self.b.append(0)
        new = len(self.b)
        self.b += bytes(at)
        struct.pack_into("<i", self.b, new, new - vt)
        for f in used:
            if shape[f] != "V":
                struct.pack_into("<" + shape[f], self.b, new + offs[f], now[f])
        for f in used:
            if shape[f] == "V":
                while len(self.b) % 4:
                    self.b.append(0)
                struct.pack_into("<I", self.b, new + offs[f], len(self.b) - (new + offs[f]))
                self.b += struct.pack(f"<I{len(now[f])}I", len(now[f]), *now[f])
        struct.pack_into("<I", self.b, ref, new - ref)
        while len(self.b) % 4:
            self.b.append(0)
