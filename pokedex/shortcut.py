"""Acceso directo de PokeLauncher en el Escritorio, con el logo.

Un .bat no puede llevar icono y un .exe sin firmar hace saltar el aviso de SmartScreen. El acceso
directo se crea en el propio PC, solo si el usuario dice que sí. Abre lo mismo que el .bat.
"""
from __future__ import annotations

import ctypes
import sys
import uuid
from pathlib import Path

from .config import APP_DIR

NAME = "PokeLauncher.lnk"
ICON = APP_DIR / "pokedex" / "assets" / "brand" / "pokelauncher.ico"


def python() -> Path:
    return Path(sys.executable).with_name("pythonw.exe")


def available() -> bool:
    return sys.platform == "win32" and python().exists()


def create(folder: Path) -> Path:
    """Crea (o cambia) el acceso directo en `folder`. Lanza OSError si Windows no deja."""
    dest = Path(folder) / NAME
    _save_link(dest, python(), f'"{APP_DIR / "main.py"}"', APP_DIR, ICON)
    return dest


def _save_link(dest: Path, target: Path, args: str, cwd: Path, icon: Path):
    """IShellLinkW + IPersistFile, sin bibliotecas aparte ni PowerShell."""
    def guid(text):
        return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)

    def call(obj, index, *params, types=()):
        """Método número `index` de la tabla del objeto COM."""
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)
        hr = proto(table[index])(obj, *params)
        if hr < 0:
            raise OSError(f"Windows ha respondido con el error 0x{hr & 0xFFFFFFFF:08X}")

    text, number, ptr = ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p
    ole32 = ctypes.WinDLL("ole32")
    started = ole32.CoInitialize(None) >= 0          # Qt ya lo ha hecho: contar y descontar
    link, file = ptr(), ptr()
    try:
        hr = ole32.CoCreateInstance(guid("00021401-0000-0000-C000-000000000046"), None, 1,
                                    guid("000214F9-0000-0000-C000-000000000046"), ctypes.byref(link))
        if hr < 0:
            raise OSError(f"Windows ha respondido con el error 0x{hr & 0xFFFFFFFF:08X}")
        call(link, 20, str(target), types=(text,))                   # SetPath
        call(link, 11, args, types=(text,))                          # SetArguments
        call(link, 9, str(cwd), types=(text,))                       # SetWorkingDirectory
        call(link, 17, str(icon), 0, types=(text, number))           # SetIconLocation
        call(link, 7, "Tus juegos de Pokémon en el PC", types=(text,))      # SetDescription
        call(link, 0, guid("0000010B-0000-0000-C000-000000000046"), ctypes.byref(file),
             types=(ptr, ptr))                                       # QueryInterface: IPersistFile
        call(file, 6, str(dest), 1, types=(text, number))            # Save
    finally:
        for obj in (file, link):
            if obj:
                table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ptr)(table[2])(obj)       # Release
        if started:
            ole32.CoUninitialize()
