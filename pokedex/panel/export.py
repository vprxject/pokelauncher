"""El equipo en el formato de Pokémon Showdown, para pegarlo allí. Solo lee.

De mejor a peor: los Pokémon que hay ahora mismo en el juego abierto, los de la última partida
guardada y, si no se puede leer ninguna de las dos, lo apuntado en el panel (especie, mote y nivel).
"""
from __future__ import annotations

import base64
import time
from datetime import datetime
from pathlib import Path

from .. import pkhex
from ..logs import log
from . import games, pkm67, pkm89
from .pkm67 import Mon
from .state import FALLEN

NOW, SAVED, NOTED = "ahora", "guardado", "apuntado"


def _context(key: str) -> str:
    return str(pkm89.GAMES[key].kind.places if key in pkm89.GAMES else pkm67.LAYOUTS[key].gen)


def by_hand(team: list[dict]) -> str:
    out = []
    for m in team:
        dex, nick = m["especie"]["valor"], m["mote"]["valor"]
        name = games.english_name(dex)
        if not name or m["estado"]["valor"] == FALLEN:
            continue
        nick = " ".join("".join(" " if c in "()@" else c for c in nick).split())
        lines = [f"{nick} ({name})" if nick and nick != games.species_name(dex) else name,
                 f"Level: {m['nivel']['valor']}"]
        out.append("\n".join(lines + ["Shiny: Yes"] * bool(m["variocolor"])))
    return "\n\n".join(out)


def team(key: str | None, live: list[Mon] | None, save: Path | None, state: dict) -> tuple[str, str, str]:
    """(texto, de dónde sale, hora del guardado). El texto va vacío si no hay a quién exportar."""
    fallen = {m["ref"] for m in state["cementerio"] if m["ref"]}
    asks = []
    if live and key and all(m.raw for m in live):
        asks.append((NOW, "", {"context": _context(key), "mons": [
            base64.b64encode(m.raw).decode() for m in live if not m.egg and m.ref not in fallen]}))
    if save:
        asks.append((SAVED, _when(save), {"save": str(save)}))
    for origin, when, ask in asks:
        try:
            sets = [s["text"] for s in pkhex.showdown(ask) if s["ref"] not in fallen]
        except pkhex.PKHeXError as e:
            log.warning("Panel: no se ha podido exportar el equipo (%s): %s", origin, e)
            continue
        if sets:
            return "\n\n".join(sets) + "\n", origin, when
    text = by_hand(state["equipo"])
    return text + "\n" * bool(text), NOTED, ""


def _when(save: Path) -> str:
    at = datetime.fromtimestamp(save.stat().st_mtime)
    return at.strftime("%H:%M" if time.time() - at.timestamp() < 12 * 3600 else "%d/%m")


def message(text: str, origin: str, when: str) -> str:
    """Lo que se lee en el botón después de copiar."""
    if not text:
        return "No hay nadie en el equipo"
    return {NOW: "Copiado: el equipo de ahora", SAVED: f"Copiado: lo guardado ({when})",
            NOTED: "Copiado: solo especie y nivel"}[origin]


TIPS = {NOW: "Tal como está en el juego en este momento. Pégalo en Showdown, en «Import»",
        SAVED: "Es el equipo de la última vez que guardaste en el juego. Pégalo en Showdown, en «Import»",
        NOTED: "No se ha podido leer la partida: va lo apuntado en el panel. En Showdown tendrás que "
               "poner tú los movimientos, el objeto y lo demás"}
