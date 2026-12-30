"""Switch con el Ryujinx que trae PokeLauncher (modo portable).

Ryujinx necesita tus claves (prod.keys, y title.keys si las tienes) y el firmware de tu
consola. No vienen con PokeLauncher: el launcher las busca en tu PC (switch_find.py) y las copia a
su sitio (emuladores/Ryujinx/portable). La portable se niega a generarse si llevan claves.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from . import logs, procs, switch_find
from .config import APP_DIR, DATA_DIR, Config, expand

RYU_DIR = APP_DIR / "emuladores" / "Ryujinx"
KEY_FILES = ("prod.keys", "title.keys")
EXTRA = ("ExtraData0", "ExtraData1")      # lo que Ryujinx apunta de cada partida


def ryujinx_exe(config: Config) -> Path | None:
    p = config.emulator("switch").get("path", "")
    exe = expand(p) if p else None
    if exe and exe.exists() and exe.name.lower().startswith("ryujinx"):
        return exe
    return None


def root(exe: Path) -> Path:
    """Carpeta de datos de Ryujinx: la «portable» de al lado si existe; si no, %APPDATA%."""
    portable = exe.parent / "portable"
    if portable.is_dir():
        return portable
    return expand("%APPDATA%") / "Ryujinx"


def keys_ok(exe: Path) -> bool:
    return (root(exe) / "system" / "prod.keys").is_file()


def firmware_ok(exe: Path) -> bool:
    reg = root(exe) / switch_find.REGISTERED
    return reg.is_dir() and any(reg.iterdir())


def save_dir(exe: Path) -> Path:
    return root(exe) / "bis" / "user" / "save"


def game_saves(exe: Path, title_id: str) -> list[Path]:
    """Las carpetas de partida de un juego (una por usuario). Cada una dice de qué juego es en
    `ExtraData`; las que no lo dicen también se devuelven, por si acaso."""
    out, unsure = [], []
    try:
        folders = [d for d in save_dir(exe).iterdir() if d.is_dir()]
    except OSError:
        return []
    for d in folders:
        owner = b""
        for name in ("ExtraData0", "ExtraData1"):
            try:
                with open(d / name, "rb") as f:
                    owner = f.read(8)
            except OSError:
                continue
            if any(owner):
                break
        if owner[::-1].hex().upper() == title_id.upper():
            out.append(d)
        elif not any(owner):
            unsure.append(d)
    return out or unsure


def own_saves(exe: Path, title_id: str) -> list[Path]:
    """Como `game_saves`, pero solo las que seguro son la partida de un usuario en ese juego. Ryujinx
    guarda ahí también otras cosas del juego (noticias, caché) con el mismo identificador."""
    out = []
    try:
        folders = sorted(d for d in save_dir(exe).iterdir() if d.is_dir() and d.name.isalnum())
    except OSError:
        return []
    for d in folders:
        who = save_owner(lambda name: (d / name).read_bytes())
        if who[:8][::-1].hex().upper() == title_id.upper() and who[32] == 1:      # 1 = de un usuario
            out.append(d)
    return out


def save_owner(read) -> bytes:
    """De qué juego (8 bytes), de qué usuario y de qué tipo (byte 32) es una partida, según su
    `ExtraData`; vacío si no lo dice. `read(nombre)` devuelve ese archivo."""
    for name in EXTRA:
        try:
            head = read(name)[:36]
        except (OSError, KeyError):
            continue
        if len(head) == 36 and any(head[:8]):
            return head
    return b""


def import_keys(exe: Path, prod_keys: Path) -> list[str]:
    """Copia prod.keys (y title.keys si está al lado). Devuelve los nombres copiados."""
    prod_keys = Path(prod_keys)
    if prod_keys.name.lower() != "prod.keys":
        raise ValueError("Elige el archivo prod.keys.")
    if prod_keys.stat().st_size > 1_000_000 or b"=" not in prod_keys.read_bytes()[:4096]:
        raise ValueError("Ese archivo no parece un prod.keys.")
    dest = root(exe) / "system"
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in KEY_FILES:
        src = prod_keys.with_name(name)
        if src.is_file():
            shutil.copy2(src, dest / name)
            copied.append(name)
    logs.log.info("Switch: claves copiadas a Ryujinx (%s)", ", ".join(copied))
    return copied


class Cancelled(Exception):
    pass


def _firmware_parts(source: Path):
    """[(identificador, [función que abre cada parte])] de una carpeta de .nca (sueltos o como
    carpeta/00, que es como los guardan los emuladores)."""
    out = []
    for p in sorted(source.iterdir()):
        m = switch_find.NCA.fullmatch(p.name)
        if m:
            parts = sorted(p.iterdir()) if p.is_dir() else [p]
            out.append((m.group(1).lower(), [lambda f=f: open(f, "rb") for f in parts]))
    return out


def put_firmware(exe: Path, source: Path, stopped=lambda: False) -> int:
    """Copia el firmware a Ryujinx (lo mismo que hace su instalador) y devuelve cuántos archivos.
    El nombre de cada .nca es el principio de su SHA-256: así se nota si alguno está dañado. Hasta
    que no está entero no se cambia el que hubiera. Con Ryujinx cerrado."""
    source = Path(source)
    reg = root(exe) / switch_find.REGISTERED
    tmp, old = reg.with_name("registered.nuevo"), reg.with_name("registered.viejo")
    shutil.rmtree(tmp, ignore_errors=True)
    if old.exists():                             # se cortó justo al cambiarlo
        if reg.exists():
            shutil.rmtree(old)
        else:
            old.rename(reg)
    z = None
    try:
        if source.is_dir():
            files = _firmware_parts(source)
        else:
            z = zipfile.ZipFile(source)
            files = [(i, [lambda n=n: z.open(n) for n in names])
                     for i, names in switch_find.zip_ncas(z.namelist()).items()]
        if len(files) < switch_find.MIN_NCAS:
            raise ValueError("Ahí no hay un firmware completo de Switch.")
        for nca, parts in files:
            if stopped():
                raise Cancelled
            dest = tmp / f"{nca}.nca" / "00"
            dest.parent.mkdir(parents=True, exist_ok=True)
            sha = hashlib.sha256()
            with open(dest, "wb") as out:
                for part in parts:
                    with part() as src:
                        while block := src.read(1 << 20):
                            sha.update(block)
                            out.write(block)
            if not sha.hexdigest().startswith(nca):
                raise ValueError("Ese firmware está dañado o incompleto: vuelve a sacarlo de tu "
                                 "consola.")
        if stopped():
            raise Cancelled
        if reg.exists():
            reg.rename(old)
        try:
            tmp.rename(reg)
        except OSError:
            if old.exists():
                old.rename(reg)
            raise
        shutil.rmtree(old, ignore_errors=True)
    except (zipfile.BadZipFile, EOFError, RuntimeError, NotImplementedError, zlib.error) as e:
        raise ValueError("Ese .zip está dañado o tiene contraseña.") from e
    finally:
        if z:
            z.close()
        shutil.rmtree(tmp, ignore_errors=True)
    logs.log.info("Switch: firmware copiado a Ryujinx (%d archivos)", len(files))
    return len(files)


@dataclass
class Setup:
    """Qué ha hecho `auto_setup`."""
    keys: Path | None = None                     # de dónde se han copiado
    firmware: Path | None = None
    open: bool = False                           # Ryujinx abierto: el firmware, cuando se cierre
    errors: list[str] = field(default_factory=list)


def auto_setup(exe: Path, where, step=lambda text: None, stopped=lambda: False) -> Setup:
    """Busca las claves y el firmware que falten y los copia a Ryujinx."""
    out = Setup()
    step("Buscando en tu PC…")
    found = switch_find.scan(where, root(exe), stopped)
    if not keys_ok(exe) and not stopped():
        for keys in found.keys:
            try:
                import_keys(exe, keys)
                out.keys = keys
                break
            except (OSError, ValueError) as e:
                out.errors.append(f"{switch_find.short(keys)}: {e}")
    if not firmware_ok(exe) and found.firmware:
        if procs.find(exe=exe):
            out.open = True
            return out
        for source in found.firmware:
            step(f"Copiando el firmware de {switch_find.short(source)}…")
            try:
                put_firmware(exe, source, stopped)
                out.firmware = source
                break
            except (OSError, ValueError) as e:
                out.errors.append(f"{switch_find.short(source)}: {e}")
    return out


def install_firmware(exe: Path, source: Path) -> subprocess.Popen:
    """Para un .xci, que solo lo sabe leer Ryujinx: lo abre con su instalador de firmware."""
    source = Path(source)
    if source.suffix.lower() != ".xci":
        raise ValueError("Elige la carpeta del firmware, su .zip o un .xci.")
    no_update_prompt(exe)
    logs.log.info("Switch: instalando firmware desde un .xci")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.Popen([str(exe), "--install-firmware", str(source)], cwd=str(exe.parent),
                            creationflags=flags)


# --- actualización del juego --------------------------------------------------------------------
def find_update(roms_dir, title_id: str) -> Path | None:
    """La actualización más nueva de ese juego (.nsp con el Title ID …800 en el nombre)."""
    base = expand(str(roms_dir)) if roms_dir else None
    if not base or not base.is_dir():
        return None
    best: tuple[int, Path] | None = None
    for p in base.rglob("*.nsp"):
        m = re.search(r"\[(0[0-9A-F]{12})800\]", p.name, re.I)
        if not m or m.group(1).upper() != title_id.upper()[:13]:
            continue
        v = re.search(r"\[v(\d+)\]", p.name, re.I)
        n = int(v.group(1)) if v else 0
        if best is None or n > best[0]:
            best = (n, p)
    return best[1] if best else None


def _write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def use_update(exe: Path, title_id: str, update: Path) -> bool:
    """Deja puesta la actualización en Ryujinx (lo mismo que «Gestionar actualizaciones»).
    Si ya hay una elegida que existe, se respeta."""
    f = root(exe) / "games" / title_id.lower() / "updates.json"
    data = _read_json(f)
    chosen = data.get("selected") or ""
    if chosen and Path(chosen).is_file():
        return False
    paths = [p for p in data.get("paths") or [] if Path(p).is_file()]
    if str(update) not in paths:
        paths.append(str(update))
    _write_json(f, {"selected": str(update), "paths": paths})
    logs.log.info("Switch: actualización puesta en Ryujinx: %s", update.name)
    return True


def current_update(exe: Path, title_id: str) -> Path | None:
    """La actualización que tiene puesta en Ryujinx, si el archivo sigue ahí."""
    chosen = _read_json(root(exe) / "games" / title_id.lower() / "updates.json").get("selected")
    return Path(chosen) if chosen and Path(chosen).is_file() else None


def has_update(exe: Path, title_id: str) -> bool:
    return current_update(exe, title_id) is not None


def _config(exe: Path) -> dict:
    """Configuración de Ryujinx; si nunca se ha abierto, la de fábrica. {} si no se entiende."""
    f = root(exe) / "Config.json"
    return _read_json(f if f.exists() else Path(__file__).with_name("ryujinx_config.json"))


def no_update_prompt(exe: Path):
    """Con la Ryujinx que trae el launcher, quita la pregunta de actualizarse al abrir: se pone
    delante y no deja instalar el firmware. Tampoco pregunta al cerrar: así el launcher puede
    cerrarla con normalidad sin quedarse esperando a un diálogo. Con Ryujinx cerrado."""
    f = root(exe) / "Config.json"
    if f.parent != exe.parent / "portable":
        return                           # la Ryujinx del usuario no se toca
    data = _config(exe)
    if data and (not f.exists() or data.get("update_checker_type") == "PromptAtStartup"
                 or data.get("show_confirm_exit")):
        if data.get("update_checker_type") == "PromptAtStartup":
            data["update_checker_type"] = "CheckInBackground"
        data["show_confirm_exit"] = False
        _write_json(f, data)


def add_game_dir(exe: Path, folder: Path) -> bool:
    """Añade la carpeta del juego a la lista de Ryujinx (con Ryujinx cerrado)."""
    f = root(exe) / "Config.json"
    data = _config(exe)
    if not data:
        return False
    dirs = data.get("game_dirs") or []
    if str(folder) not in dirs:
        data["game_dirs"] = dirs + [str(folder)]
        _write_json(f, data)
    return True


# --- multijugador (RyuLDN) --------------------------------------------------------------------------
def game_version(exe: Path, roms_dir, title_id: str) -> str:
    """Número de versión de la actualización que se usará («458752» = 1.3.2; «0» = sin ella)."""
    data = _read_json(root(exe) / "games" / title_id.lower() / "updates.json")
    path = Path(data["selected"]) if has_update(exe, title_id) else find_update(roms_dir, title_id)
    m = re.search(r"\[v(\d+)\]", path.name, re.I) if path else None
    return m.group(1) if m else ("?" if path else "0")


def set_room(exe: Path, passphrase: str, title_id: str = "") -> bool:
    """Pone Ryujinx en su multijugador por Internet con esa clave: solo se ven entre sí los que
    tienen la misma. Sin P2P pasa por el servidor de Ryujinx, así no hay que tocar ni el router
    ni el firewall. Con Ryujinx cerrado."""
    data = _config(exe)
    if not data:
        return False
    room = dict(multiplayer_mode=1, multiplayer_ldn_passphrase=passphrase,
                multiplayer_disable_p2p=True, enable_internet_access=False)
    _write_json(root(exe) / "Config.json", {**data, **room})
    own = root(exe) / "games" / title_id.lower() / "Config.json"
    if title_id and (data := _read_json(own)):       # si el juego tiene la suya, manda esa
        _write_json(own, {**data, **room})
    return True


def no_own_discord(exe: Path, title_id: str):
    """Quita el aviso de Discord de la Ryujinx que trae el launcher: ya sale el de PokeLauncher (o
    ninguno, si lo quitas en Ajustes). Con Ryujinx cerrado."""
    base = root(exe)
    if base != exe.parent / "portable":
        return                           # la Ryujinx del usuario no se toca
    for f in (base / "Config.json", base / "games" / title_id.lower() / "Config.json"):
        data = _read_json(f)
        if data.get("enable_discord_integration"):
            _write_json(f, {**data, "enable_discord_integration": False})


# --- mods (versiones randomizadas) ----------------------------------------------------------------
MOD_NAME = "PokeLauncher"


def mod_dir(exe: Path, title_id: str) -> Path:
    return root(exe) / "mods" / "contents" / title_id.lower() / MOD_NAME


def set_mod(exe: Path, title_id: str, pack: Path | None):
    """Deja puesto ese mod, o ninguno (juego original). Solo toca la carpeta «PokeLauncher»:
    tus otros mods no se tocan."""
    dest = mod_dir(exe, title_id)
    if dest.exists():
        shutil.rmtree(dest)
    if pack is None:
        return
    tmp = dest.with_name(MOD_NAME + ".nuevo")
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(pack) as z:
        for m in z.infolist():
            if not (tmp / m.filename).resolve().is_relative_to(tmp.resolve()):
                raise ValueError("El archivo del random tiene rutas no válidas.")
        z.extractall(tmp, [m for m in z.namelist() if m.startswith("romfs/")])
    tmp.rename(dest)
    logs.log.info("Switch: mod puesto en Ryujinx: %s", pack.name)


# --- datos para el randomizer ----------------------------------------------------------------------
def data_dir(title_id: str) -> Path:
    return DATA_DIR / "switch" / title_id.upper() / "datos"


def extract_dir(title_id: str) -> Path:
    """Donde se le pide a Ryujinx que extraiga (se borra después: son muchos GB)."""
    return DATA_DIR / "switch" / title_id.upper() / "extraido"
