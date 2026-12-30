"""Localizar partidas guardadas y hacer/restaurar copias de seguridad.

Dónde guarda cada emulador (por defecto):
- mGBA / melonDS  -> junto a la ROM, mismo nombre: Juego.sav (+ estados .ss0-.ss9 / .ml0-.ml9)
- Azahar (3DS)    -> <usuario Azahar>/sdmc/Nintendo 3DS/000…/000…/title/00040000/<id>/data/
- Switch          -> <datos de Ryujinx>/bis/user/save/<número>/, si solo hay una del juego. Con varios
                     usuarios u otro emulador, se elige la carpeta a mano.
Cualquier juego puede tener una carpeta de partida personalizada (save_dir).

Cada copia es un .zip con un manifest.json que recuerda las rutas originales. Al restaurar
se escribe donde el juego guarda ahora, aunque la carpeta se haya movido desde entonces.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import switch
from .catalog import EXTENSIONS
from .config import Config, expand
from .romscan import Game

SAVE_SUFFIX = re.compile(r"^\.(sav|srm|rtc|dsv|ss\d|ml\d)$", re.I)
ZERO_ID = "0" * 32


def save_paths(game: Game, config: Config) -> list[Path]:
    """Archivos o carpetas que forman la partida de este juego (existan o no)."""
    custom = config.game(game.id).get("save_dir")
    if custom:
        return [expand(custom)]

    if game.platform in ("gb", "gbc", "gba", "nds"):
        rom = game.rom_path
        found = [p for p in rom.parent.glob(glob_escape(rom.stem) + ".*")
                 if p != rom and p.suffix.lower() not in EXTENSIONS
                 and SAVE_SUFFIX.match(p.suffix)]
        return sorted(found) or [rom.with_suffix(".sav")]

    if game.platform == "3ds" and game.title_id:
        tid = game.title_id.upper()
        base = expand(config["azahar_user_dir"]) / "sdmc" / "Nintendo 3DS" / ZERO_ID / ZERO_ID
        # Solo data/: en content/ está el juego instalado (GB) y no hay que copiarlo
        return [base / "title" / tid[:8].lower() / tid[8:].lower() / "data"]

    if game.platform == "switch":
        found = switch_saves(game, config)
        return found if len(found) == 1 else []         # con varias no se adivina cuál es

    return []


def switch_saves(game: Game, config: Config) -> list[Path]:
    """Las partidas de este juego en Ryujinx, una por usuario."""
    exe = switch.ryujinx_exe(config)
    title = game.title_id or (game.entry.title_ids[0] if game.entry and game.entry.title_ids else "")
    return switch.own_saves(exe, title) if exe and title else []


def shares_save(game: Game) -> bool:
    """¿El juego original y sus versiones randomizadas usan la misma partida?"""
    return game.platform in ("3ds", "switch")


def same_save(a: Game, b: Game, config: Config) -> bool:
    return a.id == b.id or bool(set(save_paths(a, config)) & set(save_paths(b, config)))


def glob_escape(text: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", text)


def existing_save_paths(game: Game, config: Config) -> list[Path]:
    found = [p for p in save_paths(game, config) if p.exists()]
    if game.platform == "switch" and not config.game(game.id).get("save_dir"):
        # Ryujinx crea la carpeta al abrir el juego, antes de que guardes nada
        found = [p for p in found if _played(p)]
    return found


def _played(folder: Path) -> bool:
    return any(f.is_file() for sub in ("0", "1") for f in (folder / sub).rglob("*"))


# --- copias --------------------------------------------------------------

@dataclass
class Backup:
    path: Path
    created: datetime
    reason: str
    size: int

    @property
    def label(self) -> str:
        return self.created.strftime("%d/%m/%Y %H:%M:%S")


REASONS = {
    "manual": "Manual",
    "antes": "Antes de jugar",
    "despues": "Después de jugar",
    "cierre": "Antes de forzar el cierre",
    "pre-restaurar": "Antes de restaurar",
    "ruleta": "Antes de la ruleta",
    "pkhex": "Antes de PKHeX",
    "editar": "Antes de editar la ROM",
}


def _iter_files(path: Path):
    if path.is_file():
        yield path, path.name
    elif path.is_dir():
        for f in sorted(path.rglob("*")):
            if f.is_file():
                yield f, f.relative_to(path).as_posix()


def _fingerprint(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for i, p in enumerate(paths):
        for f, rel in _iter_files(p):
            h.update(f"{i}/{rel}".encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def game_backup_dir(game: Game, config: Config) -> Path:
    return config.backups_dir / game.id


def list_backups(game: Game, config: Config) -> list[Backup]:
    folder = game_backup_dir(game, config)
    result = []
    for z in folder.glob("*.zip"):
        try:
            with zipfile.ZipFile(z) as zf:
                meta = json.loads(zf.read("manifest.json"))
            created = datetime.fromisoformat(meta["created"])
            reason = meta.get("reason", "manual")
        except (KeyError, ValueError, zipfile.BadZipFile, OSError):
            continue
        result.append(Backup(z, created, reason, z.stat().st_size))
    return sorted(result, key=lambda b: b.created, reverse=True)


def _last_fingerprint(game: Game, config: Config) -> str | None:
    backups = list_backups(game, config)
    if not backups:
        return None
    with zipfile.ZipFile(backups[0].path) as zf:
        return json.loads(zf.read("manifest.json")).get("fingerprint")


def create_backup(game: Game, config: Config, reason: str = "manual",
                  skip_if_unchanged: bool = True, protect: Path | None = None) -> Path | None:
    """Crea un .zip con la partida. Devuelve None si no hay nada que copiar
    o si es idéntica a la última copia. `protect` es una copia que no se puede borrar."""
    paths = existing_save_paths(game, config)
    if not paths:
        return None
    fingerprint = _fingerprint(paths)
    if skip_if_unchanged and fingerprint == _last_fingerprint(game, config):
        return None

    folder = game_backup_dir(game, config)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    target = folder / f"{now:%Y%m%d-%H%M%S-%f}-{reason}.zip"
    manifest = {
        "game_id": game.id,
        "title": game.title,
        "created": now.isoformat(),
        "reason": reason,
        "fingerprint": fingerprint,
        "entries": [{"index": i, "type": "dir" if p.is_dir() else "file", "path": str(p)}
                    for i, p in enumerate(paths)],
    }
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for i, p in enumerate(paths):
            for f, rel in _iter_files(p):
                zf.write(f, f"files/{i}/{rel}")
    prune(game, config, protect)
    return target


def prune(game: Game, config: Config, protect: Path | None = None):
    keep = max(1, int(config["max_backups"]))
    for old in list_backups(game, config)[keep:]:
        if old.path != protect:
            old.path.unlink(missing_ok=True)


# --- restaurar -----------------------------------------------------------

class RestoreError(Exception):
    """No se puede restaurar. El mensaje es para el usuario."""


DAMAGED = "Esta copia está dañada y no se puede usar. Prueba con otra de la lista."


def _switch_destination(entry: dict, game: Game, config: Config, zf: zipfile.ZipFile) -> Path:
    """Solo donde se sabe que va la partida: ni a la de otro juego ni a otra altura de la carpeta."""
    now = save_paths(game, config)
    if not now:
        raise RestoreError("No sé cuál es la partida de este juego. Ábrelo y guarda una vez, o elige su "
                           "carpeta en ⋯ › Elegir carpeta de partida, y vuelve a restaurar.")
    dest = now[0]
    of_copy = switch.save_owner(lambda name: zf.read(f"files/{entry['index']}/{name}"))
    of_now = switch.save_owner(lambda name: (dest / name).read_bytes())
    if of_copy[:8] != of_now[:8] and dest.is_dir() and any(dest.iterdir()):
        raise RestoreError("Esta copia se hizo con otra carpeta de partida:\n"
                           f"{entry['path']}\n\nPara usarla, elige antes una carpeta como esa en "
                           "⋯ › Elegir carpeta de partida.")
    return dest


def _destination(entry: dict, game: Game, config: Config, zf: zipfile.ZipFile) -> Path:
    """Dónde va hoy este archivo o carpeta de la copia (la ruta guardada puede ser antigua)."""
    if game.platform == "switch" and entry["type"] == "dir":
        return _switch_destination(entry, game, config, zf)
    original = Path(entry["path"])
    name = re.split(r"[\\/]", entry["path"])[-1]
    custom = config.game(game.id).get("save_dir")
    if entry["type"] == "dir":
        if custom or game.platform == "3ds":
            now = save_paths(game, config)
            if now:
                return now[0]
    elif custom:
        return expand(custom) / name
    elif game.platform in ("gb", "gbc", "gba", "nds"):
        rom = game.rom_path
        if not name.startswith(rom.stem + "."):       # la ROM se ha renombrado
            name = rom.stem + Path(name).suffix
        return rom.parent / name
    if original.exists():
        return original
    raise RestoreError("No sé dónde guarda ahora este juego. Elige su carpeta en "
                       "⋯ › Elegir carpeta de partida y vuelve a restaurar.")


def _remove(path: Path):
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _unpack(zf: zipfile.ZipFile, entry: dict, tmp: Path):
    """Saca de la copia un archivo o carpeta a `tmp` (zipfile comprueba el CRC al leer)."""
    prefix = f"files/{entry['index']}/"
    members = [m for m in zf.namelist() if m.startswith(prefix) and not m.endswith("/")]
    tmp.parent.mkdir(parents=True, exist_ok=True)
    if entry["type"] != "dir":
        if len(members) != 1:
            raise RestoreError(DAMAGED)
        tmp.write_bytes(zf.read(members[0]))
        return
    tmp.mkdir()
    for m in members:
        out = (tmp / m[len(prefix):]).resolve()
        if not out.is_relative_to(tmp.resolve()):
            raise RestoreError(DAMAGED)               # ruta sospechosa dentro del zip
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(zf.read(m))


def _swap(ready: list[tuple[Path, Path]]):
    """Pone cada (nuevo, destino) en su sitio. Si algo falla, deja todo como estaba."""
    done: list[tuple[Path, Path]] = []
    try:
        for tmp, dest in ready:
            old = dest.with_name(dest.name + ".anterior")
            _remove(old)
            if dest.exists():
                dest.rename(old)
            done.append((old, dest))
            tmp.rename(dest)
    except OSError:
        for old, dest in reversed(done):
            if old.exists():
                _remove(dest)
                old.rename(dest)
        raise
    for old, _dest in done:
        _remove(old)


def restore_backup(game: Game, config: Config, backup: Path) -> Path | None:
    """Restaura una copia. Antes guarda el estado actual (por si acaso).
    Devuelve la ruta de esa copia de seguridad previa (o None).

    La partida actual no se toca hasta tener la copia entera fuera del zip. Lanza
    RestoreError u OSError si no se puede, con la partida como estaba."""
    ready: list[tuple[Path, Path]] = []
    try:
        try:
            with zipfile.ZipFile(backup) as zf:
                entries = json.loads(zf.read("manifest.json"))["entries"]
                if not entries:
                    raise RestoreError(DAMAGED)
                for entry in entries:
                    dest = _destination(entry, game, config, zf)
                    tmp = dest.with_name(dest.name + ".restaurando")
                    _remove(tmp)
                    ready.append((tmp, dest))
                    _unpack(zf, entry, tmp)
                    if game.platform == "switch" and switch.save_owner(
                            lambda name: (dest / name).read_bytes()):
                        for name in switch.EXTRA:        # de qué usuario es lo dice este Ryujinx
                            _remove(tmp / name)
                            if (dest / name).is_file():
                                shutil.copy2(dest / name, tmp / name)
        except (zipfile.BadZipFile, zlib.error, EOFError, KeyError, ValueError, TypeError,
                NotImplementedError) as e:
            raise RestoreError(DAMAGED) from e
        safety = create_backup(game, config, "pre-restaurar", skip_if_unchanged=False,
                               protect=backup)
        _swap(ready)
    finally:
        for tmp, _dest in ready:
            _remove(tmp)
    return safety
