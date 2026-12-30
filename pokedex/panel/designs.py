"""Diseños del panel: se desbloquean al completar un juego, uno normal y otro shiny.

- Las URL de las imágenes están en datos/disenos.json: {"sword": {"normal": "https://…", "shiny": ""}}.
- Lo desbloqueado, en data/panel/disenos.json. Va aparte de las partidas: un nuevo intento o
  borrar un locke no lo quita.

Un diseño se nombra «juego:variante» ("sword:shiny"); "" es el panel de siempre. El juego es la
clave del catálogo y no el `game.id`, que cambia si renombras la ROM.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

from ..catalog import BY_KEY
from ..logs import log
from . import games, store
from .state import Run, now

NORMAL, SHINY = "normal", "shiny"
VARIANTS = (NORMAL, SHINY)


# --- las URL ----------------------------------------------------------------------------------
@functools.cache
def _urls() -> dict:
    try:
        raw = json.loads((games.DATA / "disenos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.error("Panel: disenos.json no se puede leer (%s). Se usan los degradados", e)
        return {}
    return raw if isinstance(raw, dict) else {}


def split(design: str) -> tuple[str, str]:
    key, _, variant = design.partition(":")
    return key, variant


def url(design: str) -> str:
    """La imagen de ese diseño, o vacío si aún no tiene (o no es una dirección web)."""
    key, variant = split(design)
    entry = _urls().get(key)
    link = entry.get(variant) if isinstance(entry, dict) else ""
    link = link.strip() if isinstance(link, str) else ""
    return link if link.startswith(("https://", "http://")) else ""


def title(design: str) -> str:
    if not design:
        return "El de siempre"
    key, variant = split(design)
    name = BY_KEY[key].title if key in BY_KEY else key
    for start in ("Pokémon Edición ", "Pokémon "):
        name = name.removeprefix(start)
    return f"{name} shiny" if variant == SHINY else name


# --- cuándo se gana ---------------------------------------------------------------------------
def completed(s: dict) -> bool:
    """La Liga superada. Donde no hay (Leyendas Arceus), todo lo de la lista."""
    steps = [g for g in s["gimnasios"] if g["tipo"] == "liga"] or s["gimnasios"]
    return bool(steps) and all(g["conseguido"]["valor"] for g in steps)


def earned(s: dict) -> str:
    """El diseño que toca por acabar así. En el equipo cuentan también los caídos; el PC, no."""
    key = s["juego"]["clave"]
    if key not in BY_KEY or not completed(s):
        return ""
    return f"{key}:{SHINY if any(m['variocolor'] for m in s['equipo']) else NORMAL}"


# --- lo desbloqueado --------------------------------------------------------------------------
def _path() -> Path:
    return store.PANEL_DIR / "disenos.json"


def _valid(design) -> bool:
    if not isinstance(design, str):
        return False
    key, variant = split(design)
    return key in BY_KEY and variant in VARIANTS


def _load() -> dict:
    """{"disenos": {diseño: cuándo}, "partidas": {partida de locke: diseño}}"""
    path = _path()
    for p in (path, path.with_suffix(".bak")):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            return {"version": 1,
                    "disenos": {k: str(v) for k, v in raw["disenos"].items() if _valid(k)},
                    "partidas": {k: v for k, v in raw["partidas"].items() if _valid(v)}}
        except FileNotFoundError:
            continue
        except (ValueError, KeyError, TypeError, AttributeError):
            log.warning("Panel: %s está dañado", p.name)
            p.replace(p.with_name(p.name + ".dañado"))
    return {"version": 1, "disenos": {}, "partidas": {}}


def unlocked() -> list[str]:
    """Los que ya tienes, en el orden de los juegos."""
    have = _load()["disenos"]
    return [d for k in BY_KEY for v in VARIANTS if (d := f"{k}:{v}") in have]


def usable(design: str) -> str:
    """El diseño elegido, o el de siempre si no lo tienes."""
    return design if design and design in _load()["disenos"] else ""


def grant(run_id: str, design: str) -> bool:
    """Apunta que esa partida ha ganado el diseño. Devuelve si no lo tenías."""
    data = _load()
    new = design not in data["disenos"]
    data["disenos"].setdefault(design, now())
    data["partidas"][run_id] = design
    store._write(_path(), data)
    return new


def revoke(run_id: str, design: str, was_new: bool):
    data = _load()
    data["partidas"].pop(run_id, None)
    if was_new:
        data["disenos"].pop(design, None)
    store._write(_path(), data)


class Tracker:
    """Vigila una partida de locke y desbloquea su diseño cuando se completa.

    Mira cómo está la partida después de cada cambio, y no el suceso: lo que lee el lector llega
    agrupado y nunca avisa de una «medalla». Cada partida da un solo diseño, el que tocaba al
    acabar: meter un variocolor en el equipo días después no lo cambia.
    """

    def __init__(self, changed):
        self.changed = changed                  # changed(diseño, ganado): solo si cambia lo que tienes
        self.run: Run | None = None
        self._fresh: dict[str, tuple[str, bool]] = {}      # ganados desde que se abrió el juego

    def follow(self, run: Run):
        self.stop()
        self.run = run
        run.listeners.append(self._look)
        self._look({"origen": "auto"})

    def stop(self):
        if self.run and self._look in self.run.listeners:
            self.run.listeners.remove(self._look)
        self.run = None

    def _look(self, event: dict):
        try:
            self._check(event)
        except Exception:                                 # noqa: BLE001 - el juego manda
            log.exception("Panel: no se ha podido apuntar el diseño")

    def _check(self, event: dict):
        s = self.run.s
        rid, done = s["id"], completed(s)
        if not done:
            # Lo quitas tú justo después: era un error. Si lo dice el lector (has cargado una
            # partida anterior, por ejemplo), lo ganado se queda
            if rid in self._fresh and event.get("origen") == "manual":
                design, was_new = self._fresh[rid]
                revoke(rid, design, was_new)
                del self._fresh[rid]
                if was_new:
                    self.changed(design, False)
            return
        design = earned(s)
        if not design or rid in self._fresh or rid in _load()["partidas"]:
            return
        new = grant(rid, design)
        self._fresh[rid] = (design, new)
        if new:
            self.changed(design, True)
