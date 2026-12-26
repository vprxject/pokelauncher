"""Leer la memoria de un emulador que ha abierto el launcher. Solo leer.

El proceso se abre con permiso de lectura y nada más: aunque quisiera, desde aquí no se puede
escribir en él, pararlo ni meterle código. Solo se mira el proceso que se le pide.
"""
from __future__ import annotations

import sys

AVAILABLE = sys.platform == "win32"
MEM_COMMIT, PAGE_READWRITE, STILL_ACTIVE = 0x1000, 0x04, 259

if AVAILABLE:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PROCESS_VM_READ, PROCESS_QUERY_INFORMATION = 0x0010, 0x0400

    class _Info(ctypes.Structure):          # MEMORY_BASIC_INFORMATION de 64 bits
        _fields_ = [("BaseAddress", ctypes.c_uint64), ("AllocationBase", ctypes.c_uint64),
                    ("AllocationProtect", wintypes.DWORD), ("_a", wintypes.DWORD),
                    ("RegionSize", ctypes.c_uint64), ("State", wintypes.DWORD),
                    ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD), ("_b", wintypes.DWORD)]

    class _Page(ctypes.Structure):          # PSAPI_WORKING_SET_EX_INFORMATION
        _fields_ = [("address", ctypes.c_uint64), ("flags", ctypes.c_uint64)]

    _k32.K32QueryWorkingSetEx.restype = wintypes.BOOL
    _k32.K32QueryWorkingSetEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.ReadProcessMemory.restype = wintypes.BOOL
    _k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    _k32.VirtualQueryEx.restype = ctypes.c_size_t
    _k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(_Info),
                                    ctypes.c_size_t]


class Process:
    """Memoria de un proceso. `OSError` si Windows no deja abrirlo."""

    def __init__(self, pid: int):
        if not AVAILABLE:
            raise OSError("Solo en Windows")
        self._h = _k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if not self._h:
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self._h:
            _k32.CloseHandle(self._h)
            self._h = None

    def alive(self) -> bool:
        code = wintypes.DWORD()
        return bool(self._h) and bool(_k32.GetExitCodeProcess(self._h, ctypes.byref(code))) \
            and code.value == STILL_ACTIVE

    def map(self):
        """Todos los bloques: (dirección, principio de su reserva, tamaño, estado, permiso, tipo)."""
        at, info = 0, _Info()
        while self._h and _k32.VirtualQueryEx(self._h, at, ctypes.byref(info), ctypes.sizeof(info)):
            yield (info.BaseAddress, info.AllocationBase, info.RegionSize, info.State, info.Protect,
                   info.Type)
            at = info.BaseAddress + info.RegionSize
            if at >= 1 << 47:
                break

    def regions(self, least: int) -> list[tuple[int, int]]:
        """(dirección, tamaño) de los bloques de datos seguidos de al menos `least` bytes."""
        return [(at, size) for at, _, size, state, protect, _ in self.map()
                if state == MEM_COMMIT and protect == PAGE_READWRITE and size >= least]

    def in_use(self, address: int, pages: int) -> bytes | None:
        """Un byte por página de 4 KB: impar si de verdad ocupa memoria. None si no se sabe.

        Leer una página que el juego no ha tocado nunca haría que Windows la reservase."""
        ask = (_Page * pages)()
        for i in range(pages):
            ask[i].address = address + i * 4096
        if not self._h or not _k32.K32QueryWorkingSetEx(self._h, ask, ctypes.sizeof(ask)):
            return None
        return bytes(ask)[8::16]

    def read(self, address: int, size: int) -> bytes:
        """Los bytes, o b"" si ese trozo ya no se puede leer."""
        if not self._h:
            return b""
        buf, got = ctypes.create_string_buffer(size), ctypes.c_size_t()
        ok = _k32.ReadProcessMemory(self._h, address, buf, size, ctypes.byref(got))
        return buf.raw if ok and got.value == size else b""

    def chunks(self, address: int, size: int, step: int, extra: int):
        """Recorre un bloque grande: (distancia, bytes) de `step` en `step`, cada trozo con `extra`
        bytes del siguiente. Reaprovecha el mismo sitio: cada trozo solo vale hasta pedir otro."""
        data = bytearray(step + extra)
        buf, got = (ctypes.c_char * len(data)).from_buffer(data), ctypes.c_size_t()
        for off in range(0, size, step):
            n = min(step + extra, size - off)
            if self._h and _k32.ReadProcessMemory(self._h, address + off, buf, n, ctypes.byref(got)) \
                    and got.value == n:
                if n < len(data):                       # el último, más corto
                    data[n:] = bytes(len(data) - n)
                yield off, data
