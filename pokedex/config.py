"""Configuración persistente (data/config.json junto al proyecto)."""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"
CONFIG_PATH = DATA_DIR / "config.json"
COVERS_DIR = DATA_DIR / "covers"

EMULATORS = {
    "gameboy": {"label": "Game Boy / Color / Advance", "suggestion": "mGBA (mGBA.exe)"},
    "nds":     {"label": "Nintendo DS",                "suggestion": "melonDS (melonDS.exe)"},
    "3ds":     {"label": "Nintendo 3DS",               "suggestion": "Azahar (azahar.exe)"},
    "switch":  {"label": "Nintendo Switch",            "suggestion": "Ryujinx (Ryujinx.exe)"},
}

DEFAULTS = {
    "roms_dir": "",
    "backups_dir": str(DATA_DIR / "backups"),
    "auto_backup": True,
    "max_backups": 20,
    # Carpeta de usuario de Azahar/Citra (ahí dentro está sdmc/)
    "azahar_user_dir": "%APPDATA%\\Azahar",
    "emulators": {key: {"path": "", "args": "{rom}"} for key in EMULATORS},
    # Randomizer (Universal Pokémon Randomizer FVX) y dónde guardar sus ROMs
    "randomizer_dir": str(APP_DIR / "emuladores" / "UPR-FVX"),
    "random_dir": str(DATA_DIR / "randomizadas"),
    "rando_presets": {},
    # Shaders y resolución (ver pokedex/graphics.py)
    "graphics": {"gba_shader": "", "ds_scale": 3, "3ds_scale": 3, "3ds_texture_filter": 0,
                 "switch_level": "ryujinx"},
    "discord": True,                # enseñar en Discord a qué juegas (ver pokedex/discord.py)
    # Qué hacer con la ventana de Radmin VPN al cerrar el launcher:
    # "si_lo_abri" (solo si la abrió el launcher), "siempre" o "dejar"
    "radmin_al_salir": "si_lo_abri",
    "acceso_directo": "",           # carpeta del launcher para la que se ofreció, o "no"
    "online_modo": "preguntar",     # sala de 3DS: "preguntar", "iroh" (automática), "radmin" o "router"
    "online_puerto": {},            # puerto abierto en el router (para cerrarlo si algo falla)
    "online_manual": {},           # regla que has abierto tú en el router: {"ip": ..., "port": ...}
    "online_nick": "",
    "radmin_net": "",
    "radmin_net_pass": "",
    # Ajustes por juego: {"<game id>": {"save_dir": "...", "last_played": "..."}}
    "games": {},
}


def expand(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path or "")))


# Rutas que se guardan relativas a la carpeta del launcher ("{app}\...") para que se pueda
# mover o renombrar la carpeta sin que se rompa nada.
APP_TOKEN = "{app}"
PATH_KEYS = ("roms_dir", "backups_dir", "azahar_user_dir", "randomizer_dir", "random_dir",
             "pkhex_path", "cia_decryptor")
MARKERS = ("emuladores", "data", "ROMs")


def to_portable(value: str) -> str:
    if not value or not expand(value).is_absolute():
        return value
    try:
        rel = expand(value).resolve().relative_to(APP_DIR)
    except (ValueError, OSError):
        return value
    return APP_TOKEN + os.sep + str(rel) if str(rel) != "." else APP_TOKEN


def from_portable(value: str) -> str:
    if isinstance(value, str) and value.startswith(APP_TOKEN):
        rest = value[len(APP_TOKEN):].lstrip("\\/")
        return str(APP_DIR.joinpath(*re.split(r"[\\/]+", rest))) if rest else str(APP_DIR)
    return value


def repair(value: str, default: str = "") -> str:
    """Si una ruta ya no existe (la carpeta del launcher se movió o renombró), busca lo mismo
    dentro de la carpeta actual: .../emuladores/mGBA/mGBA.exe, .../data/randomizadas…"""
    if not value or expand(value).exists():
        return value
    parts = [p for p in re.split(r"[\\/]+", value) if p]
    lower = [p.lower() for p in parts]
    for marker in MARKERS:
        if marker.lower() in lower:
            idx = len(lower) - 1 - lower[::-1].index(marker.lower())
            cand = APP_DIR.joinpath(*parts[idx:])
            if cand.exists() or cand.parent.exists():
                return str(cand)
    if default and expand(default).exists():
        return default
    return value


class Config:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = path
        self.data = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                saved = {}
            for k, v in saved.items():
                if k == "emulators":
                    for ek, ev in v.items():
                        self.data["emulators"].setdefault(ek, {}).update(ev)
                else:
                    self.data[k] = v

        self._fix_paths()
        self._bundled_defaults()

    def _fix_paths(self):
        for key in PATH_KEYS:
            value = from_portable(self.data.get(key, ""))
            self.data[key] = repair(value, str(DEFAULTS.get(key, "")))
        for emu in self.data["emulators"].values():
            path = repair(from_portable(emu.get("path", "")))
            emu["path"] = path if path and expand(path).exists() else ""
        # Las copias nunca dentro de los emuladores (pasaba al elegir mal la carpeta)
        try:
            expand(self.data["backups_dir"]).resolve().relative_to(APP_DIR / "emuladores")
            self.data["backups_dir"] = DEFAULTS["backups_dir"]
        except (ValueError, OSError):
            pass

    def _bundled_defaults(self):
        """Si el launcher trae sus propios emuladores (versión portable), úsalos por defecto."""
        bundled = {
            "gameboy": APP_DIR / "emuladores" / "mGBA" / "mGBA.exe",
            "nds": APP_DIR / "emuladores" / "melonDS" / "melonDS.exe",
            "3ds": APP_DIR / "emuladores" / "Azahar" / "azahar.exe",
            "switch": APP_DIR / "emuladores" / "Ryujinx" / "Ryujinx.exe",
        }
        for key, exe in bundled.items():
            emu = self.emulator(key)
            if not emu.get("path") and exe.exists():
                emu["path"] = str(exe)
        azahar_user = APP_DIR / "emuladores" / "Azahar" / "user"
        if self.data.get("azahar_user_dir") == DEFAULTS["azahar_user_dir"] and azahar_user.is_dir():
            self.data["azahar_user_dir"] = str(azahar_user)
        roms = APP_DIR / "ROMs"
        if not self.data.get("roms_dir") and roms.is_dir():
            self.data["roms_dir"] = str(roms)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = copy.deepcopy(self.data)
        for key in PATH_KEYS:
            data[key] = to_portable(data.get(key, ""))
        for emu in data["emulators"].values():
            emu["path"] = to_portable(emu.get("path", ""))
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    # Atajos -------------------------------------------------------------
    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def game(self, game_id: str) -> dict:
        return self.data["games"].setdefault(game_id, {})

    def emulator(self, key: str) -> dict:
        return self.data["emulators"].setdefault(key, {"path": "", "args": "{rom}"})

    @property
    def backups_dir(self) -> Path:
        return expand(self.data["backups_dir"]) if self.data["backups_dir"] else DATA_DIR / "backups"
