"""Lo que el panel sabe de cada juego: gimnasios con su límite de nivel y nombres de Pokémon.

El límite es el nivel más alto del equipo de cada líder en el juego original. Si la ROM se ha
randomizado aquí con otros niveles, `gyms` los cuenta igual que el randomizer. En un hack puede no
coincidir: por eso se puede cambiar en cada partida de locke.
"""
from __future__ import annotations

import functools
import json
import math
import unicodedata
from pathlib import Path

DATA = Path(__file__).resolve().parent / "datos"
ORDINALS = ("Primer", "Segundo", "Tercer", "Cuarto", "Quinto", "Sexto", "Séptimo", "Octavo",
            "Noveno", "Décimo", "Undécimo", "Duodécimo", "Decimotercer", "Decimocuarto",
            "Decimoquinto", "Decimosexto")
MAX_GYMS = 16


@functools.cache
def _gyms() -> dict:
    return json.loads((DATA / "gimnasios.json").read_text(encoding="utf-8"))


def known(key: str | None) -> bool:
    return (key or "") in _gyms()


def gyms(key: str | None, percent: int = 0) -> list[dict]:
    """Los del juego; si no lo conocemos, ocho sin nombre ni límite.

    `percent`: cuánto cambia el randomizado los niveles de los entrenadores."""
    known = _gyms().get(key or "")
    if not known:
        return blank_gyms(8)
    out, top = [dict(g) for g in known], 0
    if percent:
        for g in out:
            # Las pruebas de Alola acaban en un dominante, que no es de un entrenador: no cambia.
            # Para que el límite no baje al llegar a una, nunca es menor que el anterior
            level = g["limite"] if g.get("tipo") == "prueba" else trainer_level(key, g["limite"], percent)
            g["limite"] = top = max(top, level)
    return out


def trainer_level(key: str | None, level: int, percent: int) -> int:
    """El nivel que deja el randomizer. Espada y Escudo quitan los decimales (`swsh.py`); el
    Universal Pokémon Randomizer redondea."""
    new = int(level * (100 + percent) / 100) if key in ("sword", "shield") else \
        math.floor(level * (1 + percent / 100) + .5)
    return max(1, min(100, new))


def percent_of(game) -> int:
    """El «Modificar niveles» de los entrenadores con el que se creó esta ROM.

    0 si no se sabe: con una cadena de ajustes pegada, el launcher no ve las opciones."""
    if not getattr(game, "randomized", False):
        return 0
    values = game.rando.get("values") if isinstance(game.rando, dict) else None
    if not isinstance(values, dict):
        return 0
    try:
        return max(-50, min(100, int(values.get("TrainersLevelModifier") or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def step_name(i: int, kind: str = "gimnasio") -> str:
    """«Tercer gimnasio», o «Gran prueba» en Alola, donde no hay gimnasios."""
    return kind.capitalize() if kind != "gimnasio" else f"{ORDINALS[min(i, MAX_GYMS - 1)]} gimnasio"


def blank_gyms(n: int) -> list[dict]:
    return [{"nombre": "", "lugar": "", "limite": 0} for _ in range(min(n, MAX_GYMS))]


@functools.cache
def species() -> tuple[str, ...]:
    """Nombres por número de la Pokédex Nacional: species()[25] es Pikachu."""
    return ("", *(DATA / "pokemon.txt").read_text(encoding="utf-8").split("\n")[:-1])


@functools.cache
def growth() -> str:
    """La curva de experiencia de cada especie (0 a 5), por su número."""
    return (DATA / "crecimiento.txt").read_text(encoding="ascii").strip()


@functools.cache
def _ninth() -> tuple[int, ...]:
    return tuple(map(int, (DATA / "nacional9.txt").read_text(encoding="ascii").split()))


def national9(number: int) -> int:
    """Escarlata y Púrpura numeran a su manera del 917 en adelante."""
    table = _ninth()
    return table[number - 917] if 0 <= number - 917 < len(table) else number


@functools.cache
def _places(gen: int | str) -> tuple[str, ...]:
    return tuple((DATA / f"lugares{gen}.txt").read_text(encoding="utf-8").split("\n"))


def place(gen: int | str, number: int) -> str:
    """Nombre del lugar donde se capturó un Pokémon; vacío si no es del mapa (intercambios, regalos…)."""
    names = _places(gen)
    return names[number] if number < len(names) else ""


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(c for c in text if c.isalnum())


@functools.cache
def _index() -> tuple[tuple[str, int], ...]:
    return tuple((_plain(n), i) for i, n in enumerate(species()) if n)


def find_species(text: str, limit: int = 5) -> list[int]:
    """Números de los Pokémon que encajan: primero los que empiezan así, luego los que lo llevan."""
    want = _plain(text)
    if not want:
        return []
    if want.isdigit():
        return [int(want)] if 0 < int(want) < len(species()) else []
    starts = [(n != want, i) for n, i in _index() if n.startswith(want)]
    inside = [(True, i) for n, i in _index() if want in n and not n.startswith(want)]
    return [i for _, i in sorted(starts)][:limit] + [i for _, i in inside][:max(0, limit - len(starts))]


def species_name(dex: int) -> str:
    return species()[dex] if 0 < dex < len(species()) else ""


@functools.cache
def _english() -> dict[int, str]:
    lines = (DATA / "pokemon_en.txt").read_text(encoding="utf-8").splitlines()
    return {int(n): name for n, name in (line.split(" ", 1) for line in lines)}


def english_name(dex: int) -> str:
    """Como lo llama Showdown. Solo se guardan los que no se llaman igual en español."""
    return _english().get(dex) or species_name(dex)
