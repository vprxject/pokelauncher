"""Sucesos de mentira para probar el panel sin emulador ni partida.

Hace de lector automático: mira cómo está la partida de locke y se inventa algo que podría
pasar. Lo usan las pruebas y tools/simular_panel.py.
"""
from __future__ import annotations

import random

from . import games, state
from .state import ALIVE, FAINTED, FALLEN, Run

TEAM = [(5, "Brasa", 23), (25, "Trueno", 22), (50, "Topo", 21), (61, "Marea", 22),
        (17, "Alita", 25), (19, "Cobre", 14)]
CASES = ("normal", "vacio", "ultima", "sinvidas", "duda", "dudas", "caidos", "medallas", "motes",
         "muchasvidas", "hack")


def demo(case: str = "normal") -> Run:
    """Una partida ya empezada, o uno de los casos raros de CASES. Solo en memoria."""
    r = Run(state.new_state("simulador", "firered", "Pokémon Edición Rojo Fuego", "gba"))
    if case == "vacio":
        return r
    for dex, nick, level in TEAM:
        r.apply({"tipo": "entra", "especie": dex, "mote": nick, "nivel": level}, "auto")
    ids = [m["id"] for m in r.s["equipo"]]
    for i in range(2):
        r.apply({"tipo": "medalla", "gimnasio": i}, "auto")
    r.apply({"tipo": "estado", "pokemon": ids[3], "estado": FAINTED})
    r.apply({"tipo": "cae", "pokemon": ids[5], "donde": "Cueva Diglett"})
    if case in ("ultima", "sinvidas"):
        for _ in range(3 if case == "ultima" else 4):
            r.apply({"tipo": "vida", "cambio": -1})
    elif case in ("duda", "dudas"):
        for i in ids[:1 if case == "duda" else 3] + ([] if case == "duda" else [ids[4]]):
            r.apply({"tipo": "estado", "pokemon": i, "estado": FAINTED}, "auto")
    elif case == "caidos":
        r.s["vidas"]["total"] = 60
        r.s["vidas"]["quedan"] = state.fact(31)
        for n in range(29):
            r.apply({"tipo": "quita", "pokemon": r.s["equipo"][-1]["id"]})
            r.apply({"tipo": "entra", "especie": 10 + n * 7, "nivel": 5 + n})
            r.apply({"tipo": "cae", "pokemon": r.s["equipo"][-1]["id"], "donde": f"Ruta {n + 1}"})
    elif case == "medallas":
        r.edit(lambda s: s.update(gimnasios=[state.new_gym(g) for g in games.blank_gyms(16)]))
        for i in range(11):
            r.apply({"tipo": "medalla", "gimnasio": i})
    elif case == "motes":
        for m in r.s["equipo"]:
            r.apply({"tipo": "datos", "pokemon": m["id"], "mote": "WWWWMMMM Wenceslao III",
                     "nivel": 100})
        r.edit(lambda s: s.update(nombre="El randomlocke interminable de los domingos"))
    elif case == "muchasvidas":
        r.edit(lambda s: s["vidas"].update(total=99))
    elif case == "hack":                         # Pokémon que no están en la Pokédex
        for m in r.s["equipo"]:
            r.apply({"tipo": "datos", "pokemon": m["id"], "especie": 0})
    return r


def something(run: Run, rng: random.Random | None = None) -> dict | None:
    """Algo que podría pasar ahora mismo, o None si no queda nada por pasar."""
    rng = rng or random.Random()
    s = run.s
    up = [m for m in s["equipo"] if m["estado"]["valor"] == ALIVE]
    down = [m for m in s["equipo"] if m["estado"]["valor"] == FAINTED]
    gone = [m for m in s["equipo"] if m["estado"]["valor"] == FALLEN]
    options: list[dict] = []
    if up:
        m = rng.choice(up)
        options += [{"tipo": "datos", "pokemon": m["id"], "nivel": m["nivel"]["valor"] + 1}] * 5
        options += [{"tipo": "estado", "pokemon": m["id"], "estado": FAINTED}] * 2
    if down:
        options += [{"tipo": "estado", "pokemon": rng.choice(down)["id"], "estado": ALIVE}] * 2
    if gone:
        options += [{"tipo": "quita", "pokemon": rng.choice(gone)["id"]}]
    if len(s["equipo"]) < state.TEAM_MAX:
        options += [{"tipo": "entra", "especie": rng.randrange(1, 387), "nivel": rng.randint(3, 40),
                     "ref": f"{rng.getrandbits(32):08X}", "ruta": f"Ruta {rng.randint(1, 25)}"}] * 3
    nxt = run.next_gym()
    if nxt and up:
        options += [{"tipo": "medalla", "gimnasio": nxt[0]}]
    if not up and s["equipo"]:
        options += [{"tipo": "derrota"}]
    return rng.choice(options) if options else None
