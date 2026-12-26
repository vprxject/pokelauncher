"""Busca en el PC lo que Switch necesita y el usuario ya tiene: claves, firmware y RomFS extraído.

Solo mira y solo cuando hace falta: en la carpeta de ROMs, la del launcher (y otras copias suyas),
Descargas, Escritorio, Documentos y las carpetas de otros emuladores de Switch. Solo el RomFS, si no
está ahí, se busca en el resto del PC: Ryujinx lo deja donde se le diga. No sale nada del PC
y los originales no se tocan; de copiarlos a su sitio se encarga switch.py.
"""
from __future__ import annotations

import os
import re
import sys
import time
import zipfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from . import swsh
from .config import APP_DIR, expand

MAX_DEPTH = 4
MAX_SECONDS = 10
MIN_NCAS = 100                                   # un firmware tiene más de 200
ZIP_SIZES = (100 * 2**20, 2 * 2**30)             # solo se abren los .zip de ese tamaño
SKIP = {"node_modules", "appdata", "windows", "program files", "program files (x86)",
        "programdata", "$recycle.bin", "system volume information", "site-packages",
        "mods", "load", "randomizadas"}          # mods: llevan un RomFS que ya está cambiado
NCA = re.compile(r"([0-9a-f]{32})(?:\.cnmt)?\.nca", re.I)
REGISTERED = Path("bis/system/Contents/registered")
YUZU_LIKE = ("yuzu", "eden", "citron", "suyu", "sudachi", "torzu")


@dataclass
class Found:
    keys: list[Path] = field(default_factory=list)          # la mejor, primero
    firmware: list[Path] = field(default_factory=list)      # carpetas o .zip; el mejor, primero
    romfs: list[tuple[Path, str | None]] = field(default_factory=list)   # (carpeta, juego si se sabe)


def places(roms_dir="") -> list[Path]:
    """Carpetas donde se busca (con sus subcarpetas)."""
    from PySide6.QtCore import QStandardPaths as Q
    out = [expand(str(roms_dir))] if roms_dir else []
    out.append(APP_DIR)
    if APP_DIR.parent != Path(APP_DIR.anchor):
        out.append(APP_DIR.parent)               # versiones anteriores del launcher
    for where in (Q.DownloadLocation, Q.DesktopLocation, Q.DocumentsLocation):
        path = Q.writableLocation(where)
        if path and Path(path) != Path.home():   # Qt devuelve la personal si no existe
            out.append(Path(path))
    return out


def emulator_places(exe: Path | None = None) -> list[Path]:
    """Datos de los emuladores de Switch. Al extraer, Windows propone la última carpeta que se usó en
    Ryujinx, que puede ser la del firmware."""
    roaming = expand("%APPDATA%")
    out = [exe.parent / "portable"] if exe else []
    return out + [roaming / n for n in ("Ryujinx", *YUZU_LIKE)]


def everywhere() -> list[Path]:
    """La carpeta personal y los discos del PC (sin los de red)."""
    out = [Path.home()]
    if sys.platform == "win32":
        import ctypes
        for n in range(26):
            root = f"{chr(65 + n)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) in (2, 3):     # extraíble o fijo
                out.append(Path(root))
    return out


def short(path: Path) -> str:
    """Ruta para enseñar, sin la carpeta personal delante."""
    try:
        return str(Path(path).relative_to(Path.home()))
    except ValueError:
        return str(path)


# --- comprobaciones -----------------------------------------------------------------------------
def keys_level(path: Path) -> int:
    """Lo nuevas que son unas claves (más alto = abren más juegos). -1 si no es un prod.keys."""
    try:
        if path.stat().st_size > 1_000_000:
            return -1
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return -1
    if not re.search(r"^\s*header_key\s*=\s*[0-9a-f]{64}\s*$", text, re.M | re.I):
        return -1
    levels = re.findall(r"^\s*master_key_([0-9a-f]{2})\s*=\s*[0-9a-f]{32}\s*$", text, re.M | re.I)
    return max((int(n, 16) for n in levels), default=-1)


def zip_ncas(names) -> dict[str, list[str]]:
    """{identificador: [partes]} de los .nca que hay en un .zip (sueltos o como carpeta/00)."""
    out: dict[str, list[str]] = {}
    for name in names:
        parts = name.split("/")
        m = NCA.fullmatch(parts[-1])
        if not m and len(parts) > 1 and re.fullmatch(r"\d\d", parts[-1]):
            m = NCA.fullmatch(parts[-2])
        if m:
            out.setdefault(m.group(1).lower(), []).append(name)
    return {k: sorted(v) for k, v in out.items()}


def is_firmware_zip(path: Path) -> bool:
    try:
        if not ZIP_SIZES[0] <= path.stat().st_size <= ZIP_SIZES[1]:
            return False
        with zipfile.ZipFile(path) as z:
            return len(zip_ncas(z.namelist())) >= MIN_NCAS
    except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError):
        return False


def _is_firmware_dir(path: Path) -> bool:
    try:
        return sum(1 for n in os.listdir(path) if NCA.fullmatch(n)) >= MIN_NCAS
    except OSError:
        return False


def _firmware_order(path: Path):
    """Primero el que ya usa otro emulador (funciona seguro); después, la versión más alta."""
    m = None
    for name in (path.name, path.parent.name):
        m = m or re.search(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{1,2})(?!\d)", name)
    try:
        when = path.stat().st_mtime
    except OSError:
        when = 0
    return path.name.lower() == "registered", tuple(map(int, m.groups())) if m else (0, 0, 0), when


# --- búsqueda -----------------------------------------------------------------------------------
def scan(where, skip: Path | None = None, stopped=lambda: False, emulators: bool = True,
         depth_max: int = MAX_DEPTH) -> Found:
    """Mira esas carpetas, primero lo menos profundo. `skip`: los datos del Ryujinx que se está
    preparando. Lo que no se puede leer se salta."""
    keys: dict[str, Path] = {}
    firmware: dict[str, Path] = {}
    romfs: dict[str, tuple[Path, str | None]] = {}
    skipped = _norm(skip) if skip else None

    def add(into, path, value=None):
        into.setdefault(_norm(path), value or path)

    def emulator(data: Path):
        if _norm(data) == skipped:
            return
        if (data / "system" / "prod.keys").is_file():
            add(keys, data / "system" / "prod.keys")
        if _is_firmware_dir(data / REGISTERED):
            add(firmware, data / REGISTERED)

    if emulators:
        roaming = expand("%APPDATA%")
        emulator(roaming / "Ryujinx")
        for k in [roaming / n / "keys" / "prod.keys" for n in YUZU_LIKE] + [
                Path.home() / ".switch" / "prod.keys"]:
            if k.is_file():
                add(keys, k)
        for n in YUZU_LIKE:
            reg = roaming / n / "nand" / "system" / "Contents" / "registered"
            if _is_firmware_dir(reg):
                add(firmware, reg)

    seen: set[str] = set()
    queue = deque((Path(p), 0) for p in where)
    end = time.monotonic() + MAX_SECONDS
    while queue and time.monotonic() < end and not stopped():
        folder, depth = queue.popleft()
        me = _norm(folder)
        if me in seen or me == skipped:
            continue
        seen.add(me)
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            continue
        names = {e.name.lower() for e in entries}
        if "bin" in names and (folder / "bin" / "pml").is_dir():
            add(romfs, folder, (folder, None))
        if "portable" in names:
            emulator(folder / "portable")
        if "emuladores" in names:                # otra copia del launcher
            emulator(folder / "emuladores" / "Ryujinx" / "portable")
            for tid in swsh.TITLE_IDS:
                for sub in ("datos", "extraido"):
                    data = swsh.find_romfs(folder / "data" / "switch" / tid / sub)
                    if data:
                        add(romfs, data, (data, tid))
        if sum(1 for e in entries if NCA.fullmatch(e.name)) >= MIN_NCAS:
            add(firmware, folder)
            continue
        for e in entries:
            low = e.name.lower()
            try:
                if e.is_symlink() or (hasattr(e, "is_junction") and e.is_junction()):
                    continue
                if e.is_dir(follow_symlinks=False):
                    inside_romfs = me in romfs and low == "bin"
                    if (depth < depth_max and low not in SKIP and not low.startswith(".")
                            and not low.endswith(".nca") and not inside_romfs):
                        queue.append((Path(e.path), depth + 1))
                elif low == "prod.keys":
                    add(keys, Path(e.path))
                elif low.endswith(".zip") and is_firmware_zip(Path(e.path)):
                    add(firmware, Path(e.path))
            except OSError:
                continue
    good = [(keys_level(k), k) for k in keys.values()]
    return Found([k for n, k in sorted(good, key=lambda x: -x[0]) if n >= 0],
                 sorted(firmware.values(), key=_firmware_order, reverse=True),
                 list(romfs.values()))


def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))
