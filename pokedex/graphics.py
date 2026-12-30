"""Ajustes gráficos de los emuladores (shaders y resolución).

El launcher guarda tus preferencias en config["graphics"] y, justo antes de
abrir un juego, las escribe en el archivo de configuración del emulador:

- mGBA     -> config.ini, [ports.qt] shader=<carpeta .shader>   (modo portable)
- melonDS  -> melonDS.toml, [3D] Renderer / [3D.GL] ScaleFactor / [Screen] UseGL
- Azahar   -> <usuario>/config/qt-config.ini, [Renderer] resolution_factor / texture_filter

Los archivos se editan línea a línea para no tocar nada más de lo que el
emulador guarda (mandos, ventanas, etc.).
"""
from __future__ import annotations

import configparser
import os
from pathlib import Path

from .config import Config, expand

DEFAULT_GRAPHICS = {
    "gba_shader": "",         # nombre de la carpeta sin ".shader"; "" = sin shader
    "ds_scale": 3,            # 1 = nativa (renderizador por software)
    "3ds_scale": 3,
    "3ds_texture_filter": 0,
    "switch_level": "ryujinx",  # Espada y Escudo: ver switch_graphics.py
}

TEXTURE_FILTERS = ["Ninguno", "Anime4K", "Bicubic", "ScaleForce", "xBRZ", "MMPX"]


def settings(config: Config) -> dict:
    g = dict(DEFAULT_GRAPHICS)
    g.update(config.data.get("graphics", {}))
    return g


# --- edición de archivos INI/TOML por secciones ----------------------------

def set_values(path: Path, section: str, values: dict[str, str], sep: str = "=") -> bool:
    """Pone key<sep>value dentro de [section]. Crea la sección o la clave si
    faltan. Devuelve True si el archivo cambió."""
    # Bytes en crudo para respetar los saltos de línea (CRLF en Windows) y la codificación
    text = path.read_bytes().decode("utf-8", "surrogateescape") if path.exists() else ""
    eol = "\r\n" if "\r\n" in text or (not text and os.name == "nt") else "\n"
    lines = text.splitlines()
    header = f"[{section}]"
    pending = dict(values)

    start = next((i for i, l in enumerate(lines) if l.strip() == header), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(header)
        lines += [f"{k}{sep}{v}" for k, v in pending.items()]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")),
                   len(lines))
        for i in range(start + 1, end):
            if "=" not in lines[i]:
                continue
            key = lines[i].split("=", 1)[0].strip()
            if key in pending:
                lines[i] = f"{key}{sep}{pending.pop(key)}"
        insert_at = end
        while insert_at > start + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1
        lines[insert_at:insert_at] = [f"{k}{sep}{v}" for k, v in pending.items()]

    new = eol.join(lines) + eol
    if new != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(new.encode("utf-8", "surrogateescape"))
        return True
    return False


# --- mGBA ------------------------------------------------------------------

def list_mgba_shaders(config: Config) -> list[tuple[str, str, str]]:
    """[(id, nombre, descripción)] de los shaders de la carpeta de mGBA."""
    exe = config.emulator("gameboy").get("path")
    folder = expand(exe).parent / "shaders" if exe else None
    result = []
    if folder and folder.is_dir():
        for d in sorted(folder.glob("*.shader")):
            parser = configparser.ConfigParser(strict=False, interpolation=None)
            try:
                parser.read(d / "manifest.ini", encoding="utf-8")
                name = parser.get("shader", "name", fallback=d.stem)
                desc = parser.get("shader", "description", fallback="")
            except configparser.Error:
                name, desc = d.stem, ""
            result.append((d.stem, name, desc))
    return result


def apply_mgba(config: Config) -> bool:
    exe = config.emulator("gameboy").get("path")
    if not exe:
        return False
    folder = expand(exe).parent
    shader = settings(config)["gba_shader"]
    shader_path = folder / "shaders" / f"{shader}.shader" if shader else None
    value = str(shader_path) if shader_path and shader_path.is_dir() else ""
    return set_values(folder / "config.ini", "ports.qt", {"shader": value})


# --- melonDS ---------------------------------------------------------------

def apply_melonds(config: Config) -> bool:
    exe = config.emulator("nds").get("path")
    if not exe:
        return False
    # Si aún no existe (melonDS sin estrenar) se crea solo con estas claves;
    # melonDS rellena el resto con sus valores por defecto.
    toml = expand(exe).parent / "melonDS.toml"
    scale = max(1, int(settings(config)["ds_scale"]))
    use_gl = scale > 1
    changed = set_values(toml, "3D", {"Renderer": "1" if use_gl else "0"}, " = ")
    changed |= set_values(toml, "3D.GL", {"ScaleFactor": str(scale)}, " = ")
    changed |= set_values(toml, "Screen", {"UseGL": "true" if use_gl else "false"}, " = ")
    return changed


# --- Azahar ----------------------------------------------------------------

def apply_azahar(config: Config) -> bool:
    user_dir = config["azahar_user_dir"]
    if not user_dir:
        return False
    # Igual que en melonDS: si no existe se crea y Azahar completa lo demás
    ini = expand(user_dir) / "config" / "qt-config.ini"
    g = settings(config)
    scale = max(1, int(g["3ds_scale"]))
    filt = int(g["3ds_texture_filter"])
    changed = set_values(ini, "Renderer", {
        "resolution_factor\\default": "false",
        "resolution_factor": str(scale),
        "texture_filter\\default": "false",
        "texture_filter": str(filt),
    })
    # El aviso de «actualización disponible» bloquea Azahar al arrancar: lo desactivamos
    changed |= set_values(ini, "Miscellaneous", {
        "check_for_update_on_start\\default": "false",
        "check_for_update_on_start": "false",
    })
    # Sin «¿Seguro que quieres parar la emulación?»: así el launcher puede cerrar Azahar
    # como si pulsaras la X (guarda normal) sin quedarse esperando a un diálogo
    changed |= set_values(ini, "UI", {
        "confirmClose\\default": "false",
        "confirmClose": "false",
        # En Discord sale lo del launcher (o nada, si lo quitas en Ajustes), no las dos cosas
        "enable_discord_presence\\default": "false",
        "enable_discord_presence": "false",
    })
    return changed


APPLIERS = {"gameboy": apply_mgba, "nds": apply_melonds, "3ds": apply_azahar}


def apply_for(emulator_key: str, config: Config) -> bool:
    fn = APPLIERS.get(emulator_key)
    return fn(config) if fn else False
