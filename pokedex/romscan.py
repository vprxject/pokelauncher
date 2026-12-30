"""Escaneo de la carpeta de ROMs e identificación de cada juego."""
from __future__ import annotations

import hashlib
import re
import struct
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import BY_KEY, CATALOG, EXTENSIONS, PLATFORMS, CatalogEntry

# Palabras que no ayudan a identificar el juego
FILLER = {"pokemon", "version", "edicion", "edition", "ed", "the", "and"}
# Plataformas intercambiables a efectos de identificación
COMPATIBLE = {"gb": {"gb", "gbc"}, "gbc": {"gb", "gbc"}}
# Archivos de Switch que no son el juego base
SWITCH_SKIP = re.compile(r"\b(update|upd|dlc|patch)\b", re.I)
TITLE_ID_RE = re.compile(r"\b(0[0-9a-f]{15})\b", re.I)


@dataclass
class Game:
    id: str
    title: str
    platform: str
    rom_path: Path
    gen: int | None = None          # None = no reconocido
    order: int = 99
    entry: CatalogEntry | None = None
    title_id: str | None = None     # 3DS / Switch
    detected_by: str = "nombre"     # "cabecera", "title id" o "nombre"
    randomized: bool = False        # ROM generada con el randomizer
    rando: dict = field(default_factory=dict)   # datos del .rando.json
    cia: object | None = None       # CiaInfo si es un .cia sin instalar
    name: str = ""                  # el que le pone el jugador a una randomizada (config, no el archivo)

    @property
    def shown(self) -> str:
        """Cómo se llama en pantalla. `title` es siempre el juego: por él se buscan partidas y copias."""
        return self.name or self.title

    @property
    def is_cia(self) -> bool:
        return self.cia is not None

    @property
    def platform_name(self) -> str:
        return PLATFORMS[self.platform]["name"]

    @property
    def emulator_key(self) -> str:
        return PLATFORMS[self.platform]["emulator"]

    @property
    def sort_key(self):
        return (self.gen or 99, self.order, self.title.lower())


# --- utilidades de texto -------------------------------------------------

def normalize(text: str) -> list[str]:
    """'Pokémon - Edición Negra 2 (España) [!]' -> ['negra', '2']"""
    text = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", text)           # quita (Europe) [!] ...
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("'", "").replace("’", "")
    tokens = re.split(r"[^a-z0-9]+", text)
    return [t for t in tokens if t and t not in FILLER]


def _contains(tokens: list[str], phrase: list[str]) -> bool:
    n = len(phrase)
    return any(tokens[i:i + n] == phrase for i in range(len(tokens) - n + 1))


def match_by_name(filename_stem: str, platform: str) -> CatalogEntry | None:
    tokens = normalize(filename_stem)
    allowed = COMPATIBLE.get(platform, {platform})
    best, best_score = None, (0, 0)
    for entry in CATALOG:
        if entry.platform not in allowed:
            continue
        for alias in entry.aliases:
            phrase = normalize(alias) or alias.split()
            if _contains(tokens, phrase):
                score = (len(phrase), len(alias))
                if score > best_score:
                    best, best_score = entry, score
    return best


# --- lectura de cabeceras ------------------------------------------------

def _read(path: Path, offset: int, size: int) -> bytes:
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            return f.read(size)
    except OSError:
        return b""


def read_gb_title(path: Path) -> str:
    return _read(path, 0x134, 16).split(b"\x00")[0].decode("ascii", "ignore").strip()


def read_gba_code(path: Path) -> str:
    return _read(path, 0xAC, 4).decode("ascii", "ignore")


def read_nds_code(path: Path) -> str:
    return _read(path, 0x0C, 4).decode("ascii", "ignore")


def read_3ds_title_id(path: Path) -> str | None:
    """Lee el Program ID de un .3ds/.cci (NCSD) o .cxi (NCCH) sin cifrar la cabecera."""
    head = _read(path, 0, 0x200)
    if len(head) < 0x200:
        return None
    ncch_offset = 0
    if head[0x100:0x104] == b"NCSD":
        ncch_offset = struct.unpack_from("<I", head, 0x120)[0] * 0x200
    ncch = _read(path, ncch_offset, 0x200)
    if len(ncch) < 0x200 or ncch[0x100:0x104] != b"NCCH":
        return None
    program_id = struct.unpack_from("<Q", ncch, 0x118)[0]
    return f"{program_id:016X}"


def identify(path: Path, platform: str) -> tuple[CatalogEntry | None, str | None, str]:
    """Devuelve (entrada del catálogo, title_id, método de detección)."""
    title_id = None
    if platform in ("gb", "gbc"):
        title = read_gb_title(path)
        for e in CATALOG:
            if e.platform in ("gb", "gbc") and any(title.startswith(h) for h in e.header):
                return e, None, "cabecera"
    elif platform == "gba":
        code = read_gba_code(path)
        for e in CATALOG:
            if e.platform == "gba" and code[:3] in e.header:
                return e, None, "cabecera"
    elif platform == "nds":
        code = read_nds_code(path)
        for e in CATALOG:
            if e.platform == "nds" and code[:3] in e.header:
                return e, None, "cabecera"
    elif platform == "3ds":
        title_id = read_3ds_title_id(path)
        if title_id:
            for e in CATALOG:
                if title_id in e.title_ids:
                    return e, title_id, "title id"
    elif platform == "switch":
        m = TITLE_ID_RE.search(path.stem)
        if m:
            title_id = m.group(1).upper()
            for e in CATALOG:
                if title_id in e.title_ids:
                    return e, title_id, "title id"

    entry = match_by_name(path.stem, platform)
    if entry and not title_id and entry.title_ids:
        title_id = entry.title_ids[0]
    return entry, title_id, "nombre"


# --- escaneo -------------------------------------------------------------

def slug(text: str) -> str:
    s = "-".join(normalize(text)) or "rom"
    return s[:40]


def make_id(path: Path, platform: str) -> str:
    # Estable mientras no renombres el archivo (aunque lo muevas de carpeta)
    h = hashlib.sha1(path.name.lower().encode()).hexdigest()[:6]
    return f"{platform}-{slug(path.stem)}-{h}"


def is_switch_extra(path: Path) -> bool:
    if SWITCH_SKIP.search(path.stem):
        return True
    m = TITLE_ID_RE.search(path.stem)
    # Las actualizaciones acaban en 800 y los DLC no acaban en 000
    return bool(m) and not m.group(1).upper().endswith("000")


def read_ncch_title_id(path: Path) -> str | None:
    """Program ID de un contenido NCCH (.app instalado, .cxi). La cabecera nunca va cifrada."""
    ncch = _read(path, 0, 0x200)
    if len(ncch) < 0x200 or ncch[0x100:0x104] != b"NCCH":
        return None
    return f"{struct.unpack_from('<Q', ncch, 0x118)[0]:016X}"


def scan_azahar_installed(user_dir: str | Path) -> list[Game]:
    """Juegos instalados en Azahar/Citra desde un .cia.

    Están en <usuario>/sdmc/Nintendo 3DS/<id0>/<id1>/title/00040000/<id>/content/*.app
    (00040000 = juegos; las actualizaciones y DLC van en otras carpetas y se ignoran).
    Se arranca el .app principal: el primero que tenga cabecera NCCH.
    """
    base = Path(user_dir) / "sdmc" / "Nintendo 3DS"
    if not base.is_dir():
        return []
    games: list[Game] = []
    seen: set[str] = set()
    for title_dir in sorted(base.glob("*/*/title/00040000/*")):
        content = title_dir / "content"
        if not content.is_dir():
            continue
        for app in sorted(content.glob("*.app")):
            title_id = read_ncch_title_id(app)
            if not title_id:
                continue
            if title_id in seen:
                break
            seen.add(title_id)
            entry = next((e for e in CATALOG if title_id in e.title_ids), None)
            gid = f"3ds-instalado-{title_id.lower()}"
            if entry:
                games.append(Game(gid, entry.title, "3ds", app, entry.gen, entry.order,
                                  entry, title_id, "instalado en Azahar"))
            else:
                games.append(Game(gid, f"Juego 3DS {title_id}", "3ds", app,
                                  title_id=title_id, detected_by="instalado en Azahar"))
            break
    return games


def scan(roms_dir: str | Path | None, azahar_user_dir: str | Path | None = None,
         random_dir: str | Path | None = None) -> list[Game]:
    games: list[Game] = _scan_folder(roms_dir, exclude=random_dir) if roms_dir else []
    games = _one_per_switch_title([g for g in games if g.rom_path.suffix.lower() != ".pkmod"])
    cias = [g for g in games if g.is_cia]
    games = [g for g in games if not g.is_cia]
    have = {g.title_id for g in games if g.platform == "3ds" and g.title_id}
    if azahar_user_dir:
        # Si ya tienes ese juego como archivo .3ds/.cxi, no se duplica
        inst = [g for g in scan_azahar_installed(azahar_user_dir) if g.title_id not in have]
        games += inst
        have |= {g.title_id for g in inst}
    # Un .cia solo sale mientras ese juego no esté instalado ni como archivo
    seen: set[str] = set()
    for g in cias:
        if g.title_id not in have and g.title_id not in seen:
            seen.add(g.title_id)
            games.append(g)
    games.sort(key=lambda g: g.sort_key)
    return games


def _one_per_switch_title(games: list[Game]) -> list[Game]:
    """El mismo juego de Switch en .xci y .nsp sale una sola vez (mejor el .xci)."""
    best: dict[str, Game] = {}
    for g in games:
        if g.platform == "switch" and g.title_id:
            now = best.get(g.title_id)
            if now is None or (g.rom_path.suffix.lower() == ".xci"
                               and now.rom_path.suffix.lower() != ".xci"):
                best[g.title_id] = g
    return [g for g in games if g.platform != "switch" or not g.title_id
            or best[g.title_id] is g]


def scan_randomized(random_dir: str | Path) -> list[Game]:
    """ROMs generadas por el randomizer (con su .rando.json al lado)."""
    import json
    games = _scan_folder(random_dir)
    for g in games:
        g.randomized = True
        g.id = "rnd-" + g.id
        try:
            g.rando = json.loads(Path(str(g.rom_path) + ".rando.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            g.rando = {}
        if g.rando.get("base_title"):
            g.title = g.rando["base_title"]
    games.sort(key=lambda g: (g.sort_key, g.rom_path.stat().st_mtime if g.rom_path.exists() else 0))
    return games


def _scan_folder(roms_dir: str | Path, exclude: str | Path | None = None) -> list[Game]:
    root = Path(roms_dir).expanduser()
    if not root.is_dir():
        return []
    skip = Path(exclude).expanduser().resolve() if exclude else None
    games: list[Game] = []
    # Primero la extensión, que no toca el disco: puede haber miles de archivos que no son juegos
    # (un RomFS extraído, por ejemplo) y mirarlos uno a uno retrasaba el arranque varios segundos
    found = [p for p in root.rglob("*") if p.suffix.lower() in EXTENSIONS or p.suffix.lower() == ".cia"]
    for path in sorted(found):
        if not path.is_file():
            continue
        if skip and path.resolve().is_relative_to(skip):
            continue
        if path.suffix.lower() == ".cia":
            game = _cia_game(path)
            if game:
                games.append(game)
            continue
        platform = EXTENSIONS.get(path.suffix.lower())
        if not platform:
            continue
        if platform == "switch" and is_switch_extra(path):
            continue
        entry, title_id, method = identify(path, platform)
        if entry:
            game = Game(make_id(path, platform), entry.title, platform, path,
                        entry.gen, entry.order, entry, title_id, method)
        else:
            nice = re.sub(r"[\(\[].*?[\)\]]", "", path.stem).replace("_", " ").strip()
            game = Game(make_id(path, platform), nice or path.stem, platform, path,
                        title_id=title_id, detected_by="desconocido")
        games.append(game)
    games.sort(key=lambda g: g.sort_key)
    return games


def _cia_game(path: Path) -> Game | None:
    """Un .cia de juego (las actualizaciones y DLC se instalan junto con él)."""
    from .cia import read_cia
    info = read_cia(path)
    if not info or info.kind != "game":
        return None
    entry = next((e for e in CATALOG if info.title_id in e.title_ids), None)
    gid = f"3ds-cia-{info.title_id.lower()}"
    if entry:
        return Game(gid, entry.title, "3ds", path, entry.gen, entry.order, entry,
                    info.title_id, ".cia sin instalar", cia=info)
    nice = re.sub(r"[\(\[].*?[\)\]]", "", path.stem).replace("_", " ").strip()
    return Game(gid, nice or path.stem, "3ds", path, title_id=info.title_id,
                detected_by=".cia sin instalar", cia=info)


__all__ = ["Game", "scan", "identify", "match_by_name", "normalize", "BY_KEY"]
