"""PKHeX dentro de PokeLauncher.

- PokeBridge (emuladores/PokeBridge) es un programa pequeño hecho con PKHeX.Core que lee
  una partida y aplica cambios sencillos: dar objetos, meter Pokémon o huevos en la caja,
  subir IVs/EVs, cambiar habilidad o naturaleza y los castigos de la ruleta.
- PKHeX (emuladores/PKHeX) es el editor completo, para abrirlo con la partida del juego.

Los dos necesitan .NET 10: la versión portable lo trae en emuladores/dotnet; si no está,
se usa el que haya instalado en Windows.

Antes de tocar una partida siempre se hace una copia de seguridad, y nunca se toca si el
juego está abierto (el emulador la machacaría al guardar).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import logs, saves
from .config import APP_DIR, Config, expand
from .romscan import Game

TOOLS_DIR = APP_DIR / "emuladores"
BRIDGE_DLL = TOOLS_DIR / "PokeBridge" / "PokeBridge.dll"
BUNDLED_DOTNET = TOOLS_DIR / "dotnet"
BUNDLED_PKHEX = TOOLS_DIR / "PKHeX" / "PKHeX.exe"

BATTERY_SUFFIXES = {".sav", ".srm", ".dsv"}
# Nombre del archivo de partida dentro de la carpeta de datos (3DS / Switch)
FOLDER_SAVE_NAMES = ("main", "savedata.bin", "SaveData.bin")


class PKHeXError(Exception):
    """Error con un mensaje para enseñar tal cual al usuario."""


# --- .NET ------------------------------------------------------------------------------------
def _has_runtime(root: Path) -> bool:
    shared = root / "shared" / "Microsoft.NETCore.App"
    return shared.is_dir() and any(p.name.split(".")[0].isdigit() and int(p.name.split(".")[0]) >= 10
                                   for p in shared.iterdir() if p.is_dir())


def dotnet_exe() -> Path | None:
    """dotnet.exe portable (emuladores/dotnet) o el instalado en el sistema."""
    exe = "dotnet.exe" if sys.platform == "win32" else "dotnet"
    if (BUNDLED_DOTNET / exe).exists() and _has_runtime(BUNDLED_DOTNET):
        return BUNDLED_DOTNET / exe
    candidates = []
    if os.environ.get("DOTNET_ROOT"):
        candidates.append(Path(os.environ["DOTNET_ROOT"]))
    if sys.platform == "win32":
        candidates.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "dotnet")
    for root in candidates:
        if (root / exe).exists() and _has_runtime(root):
            return root / exe
    found = shutil.which("dotnet")
    if found and _has_runtime(Path(found).resolve().parent):
        return Path(found)
    return None


def dotnet_env() -> dict:
    env = dict(os.environ)
    env.update({"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1",
                "DOTNET_ROLL_FORWARD": "Major"})
    exe = dotnet_exe()
    if exe:
        env["DOTNET_ROOT"] = str(exe.parent)
        if sys.platform == "win32":
            env["DOTNET_ROOT(x86)"] = str(exe.parent)
    return env


def bridge_ready() -> tuple[bool, str]:
    if not BRIDGE_DLL.exists():
        return False, "Falta PokeBridge (emuladores/PokeBridge). Descarga la versión portable completa."
    if not dotnet_exe():
        return False, ("Falta .NET 10 (emuladores/dotnet). Descarga la versión portable completa "
                       "o instala el «.NET Desktop Runtime 10».")
    return True, ""


# --- PKHeX -----------------------------------------------------------------------------------
def pkhex_path(config: Config) -> Path | None:
    custom = config.data.get("pkhex_path")
    if custom and expand(custom).exists():
        return expand(custom)
    return BUNDLED_PKHEX if BUNDLED_PKHEX.exists() else None


# --- partidas --------------------------------------------------------------------------------
def save_file(game: Game, config: Config) -> Path | None:
    """El archivo de partida que entiende PKHeX (no los estados guardados)."""
    files: list[Path] = []
    for p in saves.existing_save_paths(game, config):
        if p.is_file():
            if p.suffix.lower() in BATTERY_SUFFIXES or game.platform in ("3ds", "switch"):
                files.append(p)
        elif p.is_dir():
            if game.platform == "switch" and (p / "0").is_dir():
                p = p / "0"                          # la que carga Ryujinx; «1» es la de trabajo
            for name in FOLDER_SAVE_NAMES:
                files.extend(f for f in p.rglob(name) if f.is_file())
            if not files:
                files.extend(f for f in p.rglob("*.sav") if f.is_file())
    if not files:
        return None
    # La más reciente y, a igualdad, la más grande
    return max(files, key=lambda f: (f.stat().st_mtime, f.stat().st_size))


def missing_save_hint(game: Game) -> str:
    if game.platform == "switch":
        return ("No encuentro la partida de este juego. Ábrelo y guarda una vez. Si ya habías guardado, "
                "elige su carpeta en la Biblioteca (menú «⋯» › Elegir carpeta de partida).")
    return ("No hay partida de este juego todavía. Juega y guarda al menos una vez dentro "
            "del juego.")


# --- PokeBridge ------------------------------------------------------------------------------
def _run(args: list[str], timeout: int = 90) -> dict:
    ok, why = bridge_ready()
    if not ok:
        raise PKHeXError(why)
    cmd = [str(dotnet_exe()), str(BRIDGE_DLL), *args]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, env=dotnet_env(),
                              creationflags=flags)
    except subprocess.TimeoutExpired as e:
        raise PKHeXError("PokeBridge ha tardado demasiado y se ha cancelado.") from e
    except OSError as e:
        raise PKHeXError(f"No se pudo ejecutar PokeBridge: {e}") from e
    out = proc.stdout.decode("utf-8", "replace").strip().splitlines()
    for line in reversed(out):
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                break
            if not data.get("ok"):
                logs.log.warning("PokeBridge %s: %s", args[0], data.get("error"))
                if data.get("detail"):
                    logs.log.warning("%s", data["detail"])
                raise PKHeXError(data.get("error") or "Error desconocido de PokeBridge.")
            return data
    err = proc.stderr.decode("utf-8", "replace").strip()
    logs.log.error("PokeBridge %s no respondió bien (código %s): %s", args[0], proc.returncode,
                   err[-800:])
    if "You must install or update .NET" in err or "framework" in err.lower():
        raise PKHeXError("Falta .NET 10 para usar PKHeX. Descarga la versión portable completa "
                         "o instala el «.NET Desktop Runtime 10».")
    raise PKHeXError("PokeBridge no ha respondido bien." + (f"\n\n{err[-600:]}" if err else ""))


def showdown(ask: dict) -> list[dict]:
    """El equipo en formato Showdown: [{"ref", "text"}]. `ask` lleva {"save": partida} o
    {"context", "mons"}, con los Pokémon tal como están en la memoria del juego. Solo lee."""
    fd, tmp = tempfile.mkstemp(prefix="pokebridge-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(ask, fh)
        return _run(["team", "@" + tmp], timeout=30)["sets"]
    finally:
        Path(tmp).unlink(missing_ok=True)


_cache: dict[str, tuple[tuple, dict]] = {}


def load(path: Path) -> dict:
    """Información de la partida + catálogo (Pokémon, objetos...) del juego."""
    st = path.stat()
    key = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(str(path))
    if hit and hit[0] == key:
        return hit[1]
    data = _run(["load", str(path)])
    _cache[str(path)] = (key, data)
    return data


def apply(game: Game, config: Config, path: Path, action: dict, reason: str = "ruleta") -> str:
    """Copia de seguridad y aplica una acción. Devuelve el mensaje para el usuario."""
    saves.create_backup(game, config, reason, skip_if_unchanged=False)
    fd, tmp = tempfile.mkstemp(prefix="pokebridge-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(action, fh, ensure_ascii=False)
        logs.log.info("Ruleta → %s: %s", game.title, action)
        data = _run(["apply", str(path), "@" + tmp])
        logs.log.info("Ruleta → %s: %s", game.title, data.get("message"))
    finally:
        Path(tmp).unlink(missing_ok=True)
        _cache.pop(str(path), None)
    return data.get("message", "Hecho.")


# --- qué hace cada opción de la ruleta en la partida -------------------------------------------
# Las opciones que no tocan la partida son «solo regla» (las cumplís vosotros).
ACTIONS = {
    "parche": "parche", "capsula": "capsula", "huevo": "huevo", "competitivo": "item:competitivo",
    "evolutivo": "item:evolutivo", "baya": "item:baya", "iris": "fixed:shiny_charm",
    "pokemon": "pokemon", "legendario": "legendario", "evs": "evs", "ivs": "ivs",
    "caramelo": "fixed:rare_candy", "mt": "item:mt", "menta": "menta",
    "p_objeto": "p_objeto", "p_pc": "p_pc", "p_dinero": "p_dinero", "p_liberar": "p_liberar",
}
PENALTIES = {"p_objeto", "p_pc", "p_dinero", "p_liberar"}

ITEM_CATEGORY_TITLES = {
    "competitivo": "objeto competitivo", "evolutivo": "objeto evolutivo", "baya": "baya",
    "mt": "MT", "menta": "menta",
}


def action_for(option) -> str:
    """Acción de una opción de la ruleta ("" = solo regla)."""
    if getattr(option, "custom", False):
        return getattr(option, "action", "") or ""
    return ACTIONS.get(getattr(option, "id", ""), getattr(option, "action", "") or "")


def pid_locked(mon: dict, gen: int, what: str = "ability") -> bool:
    """En las primeras generaciones la habilidad (Gen 3-5) y la naturaleza (Gen 3-4) salen del
    PID: cambiarlas le genera uno nuevo y un variocolor dejaría de serlo."""
    last = 4 if what == "nature" else 5
    return 3 <= gen <= last and bool(mon.get("shiny"))


def ability_target(mon: dict, hidden: bool, gen: int) -> str | None:
    """Habilidad que tendría tras el parche/cápsula, o None si no cambia."""
    if pid_locked(mon, gen) and not (hidden and gen == 5):
        return None
    ab = mon.get("abilities") or []
    idx = mon.get("ability_index", 0)
    if hidden:
        return ab[2]["name"] if len(ab) > 2 and idx != 2 and ab[2]["id"] else None
    if len(ab) >= 2 and ab[0]["id"] != ab[1]["id"] and idx in (0, 1):
        return ab[1 - idx]["name"]
    return None


def availability(action: str, info: dict, randomized: bool = False) -> tuple[bool, str]:
    """¿Se puede aplicar en este juego? Si no, explica por qué (y queda como regla)."""
    gen = info.get("generation", 0)
    feat = info.get("features", {})
    cat = info.get("catalog", {})
    party = [p for p in info.get("party", []) if not p.get("egg")]
    if action.startswith("item:"):
        key = action.split(":", 1)[1]
        if key == "menta":
            return availability("menta", info, randomized)
        if not cat.get(key):
            return False, f"Este juego no tiene {ITEM_CATEGORY_TITLES.get(key, 'esos objetos')}s."
        return True, ""
    if action == "fixed:shiny_charm":
        return (True, "") if feat.get("shiny_charm") else (False, "Este juego no tiene Amuleto Iris.")
    if action == "fixed:rare_candy":
        return (True, "") if feat.get("rare_candy") else (False, "Este juego no tiene Caramelo raro.")
    if action in ("pokemon", "legendario"):
        if info.get("box_free", 0) <= 0:
            return False, "Las cajas del PC están llenas."
        if action == "legendario" and not any(s.get("l") for s in cat.get("species", [])):
            return False, "Este juego no tiene legendarios."
        return True, ""
    if action == "huevo":
        if not feat.get("eggs"):
            return False, "Este juego no tiene huevos."
        if info.get("box_free", 0) <= 0:
            return False, "Las cajas del PC están llenas."
        return True, ""
    if action in ("evs", "ivs"):
        if action == "evs" and not feat.get("evs"):
            return False, "Este juego no usa EVs."
        return (True, "") if party else (False, "No tienes Pokémon en el equipo.")
    if action in ("parche", "capsula"):
        item = feat.get("patch_item" if action == "parche" else "capsule_item")
        if item:
            return True, ""
        if action == "parche" and not feat.get("hidden_ability"):
            return False, "Este juego no tiene habilidades ocultas."
        if not feat.get("abilities"):
            return False, "Este juego no tiene habilidades."
        if randomized:
            return False, ("Esta ROM está randomizada: PKHeX no conoce sus habilidades, así que "
                           "cámbiala tú a mano.")
        if not party:
            return False, "No tienes Pokémon en el equipo."
        if not any(ability_target(m, action == "parche", gen) for m in party):
            return False, ("Ningún Pokémon del equipo puede cambiar de habilidad (solo tienen una "
                           "o ya tienen la oculta).")
        return True, ""
    if action == "menta":
        if feat.get("mint_items"):
            return True, ""
        if not feat.get("natures"):
            return False, "Este juego no tiene naturalezas."
        if not party:
            return False, "No tienes Pokémon en el equipo."
        if not any(not pid_locked(m, gen, "nature") for m in party):
            return False, "Solo tienes variocolores y en este juego perderían el brillo."
        return True, ""
    if action == "p_objeto":
        if not feat.get("held_items"):
            return False, "En este juego los Pokémon no llevan objetos."
        if not any(p.get("held_item") for p in party):
            return False, "Ningún Pokémon del equipo lleva objeto. ¡Te libras!"
        return True, ""
    if action == "p_pc":
        return (True, "") if len(party) >= 2 else (False, "Solo tienes un Pokémon en el equipo.")
    if action == "p_dinero":
        return (True, "") if info.get("money", 0) > 0 else (False, "No tienes dinero. ¡Te libras!")
    if action == "p_liberar":
        return (True, "") if info.get("boxed") else (False, "No tienes Pokémon en las cajas.")
    return False, "Esta opción es una regla: no cambia nada en la partida."
