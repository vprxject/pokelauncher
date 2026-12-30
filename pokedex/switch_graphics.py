"""Imagen de Espada y Escudo en Ryujinx: resolución, suavizado de bordes y nitidez de texturas.

Ryujinx admite una configuración por juego (games/<Title ID>/Config.json) que sustituye entera a la
general, multijugador y mandos incluidos. Por eso la que crea el launcher se pone al día con la
general cada vez que se abre el juego. Así los ajustes de imagen no afectan a tus otros juegos.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import logs, swsh, switch

RYUJINX = "ryujinx"                      # no tocar nada: como lo tenga Ryujinx
LEVELS = {
    RYUJINX: ("Como lo tenga Ryujinx", {}),
    "equilibrado": ("Equilibrado (2×)", {"res_scale": 2, "anti_aliasing": "SmaaMedium",
                                         "max_anisotropy": 8}),
    "alto": ("Alto (3×)", {"res_scale": 3, "anti_aliasing": "SmaaHigh", "max_anisotropy": 16}),
    "maximo": ("Máximo (4×)", {"res_scale": 4, "anti_aliasing": "SmaaUltra", "max_anisotropy": 16}),
}
KEYS = ("res_scale", "anti_aliasing", "max_anisotropy")
MARK = "PokeLauncher.json"               # al lado: qué había antes de que el launcher tocara nada


def config_file(exe: Path, title_id: str) -> Path:
    return switch.root(exe) / "games" / title_id.lower() / "Config.json"


def _synced(ours: dict, seen: dict, general: dict) -> dict:
    """La configuración que creó el launcher, al día con la general. Se conserva lo que cambiaste
    con el juego abierto (Ryujinx lo guarda aquí) salvo que lo hayas cambiado después en la general."""
    if ours.get("version") != general.get("version"):
        return dict(general)
    out = {k: ours[k] if k in ours and k in seen and seen[k] == v else v
           for k, v in general.items()}
    out.update({k: v for k, v in general.items() if k.startswith("multiplayer_")
                or k == "enable_internet_access"})             # la sala online se pone en la general
    return out


def apply(exe: Path, title_id: str, level: str) -> bool:
    """Deja puesto ese nivel, con Ryujinx cerrado. False si no se ha podido leer la configuración."""
    if title_id.upper() not in swsh.TITLE_IDS:
        return True
    f = config_file(exe, title_id)
    mark_file = f.with_name(MARK)
    mark, current = switch._read_json(mark_file), switch._read_json(f)
    values = LEVELS.get(level, LEVELS[RYUJINX])[1]
    if not values:
        if mark:
            _undo(f, current, mark)
            mark_file.unlink(missing_ok=True)
        return True

    if current and not mark.get("general"):                    # la hizo el usuario en Ryujinx
        before = mark.get("antes") or {k: current.get(k) for k in KEYS}
        new_mark, data = {"antes": before}, current
    else:
        general = switch._config(exe)
        if not general:
            return False
        if f.exists() and not current:
            os.replace(f, f.with_name(f.name + ".dañado"))     # Ryujinx tampoco la entiende
        new_mark, data = {"general": general}, _synced(current, mark.get("general") or {}, general)
        data["use_input_global_config"] = True                 # los mandos, siempre los generales
    data = {**data, **values}
    if new_mark != mark:                                       # primero, cómo volver atrás
        switch._write_json(mark_file, new_mark)
    if data != current:
        switch._write_json(f, data)
        logs.log.info("Switch: imagen «%s» puesta en Ryujinx", level)
    return True


def _undo(f: Path, current: dict, mark: dict):
    if mark.get("general"):
        if f.exists():                                         # la creó el launcher: se aparta
            os.replace(f, f.with_name(f.name + ".quitado"))
    elif current:
        old = mark.get("antes") or {}
        data = {k: v for k, v in current.items() if k not in KEYS}
        data.update({k: v for k, v in old.items() if v is not None})
        switch._write_json(f, data)
