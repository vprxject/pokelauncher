"""Ruleta para lockes: opciones con probabilidad, reparto de casillas y tiradas.

Cada ruleta (ganador / perdedor) es una lista de opciones con un peso en %. La tirada
respeta el porcentaje exacto; las casillas de la rueda son solo la representación
visual: cada opción ocupa más o menos casillas según su peso (mínimo una si su peso es
mayor que 0) y se reparten intercaladas por toda la rueda.
"""
from __future__ import annotations

import math
import random
import uuid
import zlib
from dataclasses import asdict, dataclass, field
from datetime import datetime

from .config import Config

WHEELS = ("ganador", "perdedor")
WHEEL_TITLES = {"ganador": "Ganador", "perdedor": "Perdedor"}
DITTO = 132
MAX_HISTORY = 100


@dataclass
class Option:
    name: str
    weight: float = 5.0          # porcentaje (no hace falta que sumen 100: se reparte en proporción)
    pokemon: int = DITTO         # número de la Pokédex Nacional (o forma de PokeAPI)
    pokemon_name: str = "Ditto"
    desc: str = ""
    shiny: bool = False
    custom: bool = False
    action: str = ""             # qué hace en la partida (ver pkhex.ACTIONS); "" = solo regla
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])


def _o(oid, name, weight, dex, pname, desc="", shiny=False):
    return Option(name=name, weight=weight, pokemon=dex, pokemon_name=pname, desc=desc,
                  shiny=shiny, id=oid)


def default_options(wheel: str) -> list[Option]:
    if wheel == "ganador":
        return [
            _o("parche", "Parche habilidad", 5, 571, "Zoroark",
               "Cambia un Pokémon a su habilidad oculta."),
            _o("capsula", "Cápsula habilidad", 7, 570, "Zorua",
               "Cambia la habilidad de un Pokémon por la otra normal."),
            _o("huevo", "Huevo aleatorio", 7, 113, "Chansey",
               "Recibes un huevo de un Pokémon al azar."),
            _o("competitivo", "Objeto competitivo", 7, 417, "Pachirisu",
               "Un objeto de combate a elegir (Restos, Cinta Elección, Vidasfera…)."),
            _o("nada", "Nada", 12, 568, "Trubbish", "Esta vez no hay premio."),
            _o("evolutivo", "Objeto evolutivo", 7, 133, "Eevee",
               "Una piedra u objeto para evolucionar a un Pokémon."),
            _o("baya", "Baya", 10, 446, "Munchlax", "Una baya a elegir."),
            _o("iris", "Amuleto Iris", 2, 130, "Gyarados",
               "Más probabilidad de encontrar Pokémon variocolor.", shiny=True),
            _o("pokemon", "Pokémon a elegir", 4, 448, "Lucario",
               "Elige un Pokémon (no legendario) para tu equipo."),
            _o("legendario", "Legendario a elegir", 1, 384, "Rayquaza",
               "Elige un Pokémon legendario."),
            _o("niveles", "+2 niveles", 6, 93, "Haunter",
               "+2 niveles por encima del level cap en el siguiente combate."),
            _o("evs", "Subir EVs", 6, 10191, "Urshifu (Estilo Fluido)",
               "Sube al máximo los EVs de una estadística de un Pokémon."),
            _o("ivs", "Subir IVs", 5, 892, "Urshifu (Estilo Brusco)",
               "Sube al máximo los IVs de una estadística de un Pokémon."),
            _o("caramelo", "Caramelo raro", 0, 531, "Audino",
               "Un Caramelo raro (respetando el level cap)."),
            _o("retirar", "Vuelve a tirar", 5, 202, "Wobbuffet", "Gira otra vez."),
            _o("mt", "MT a elegir", 5, 235, "Smeargle", "Una MT a elegir para tu equipo."),
            _o("menta", "Menta a elegir", 5, 177, "Natu",
               "Una menta para cambiar la naturaleza de un Pokémon."),
            _o("revivir", "Revivir a un caído", 1, 250, "Ho-Oh",
               "Un Pokémon muerto vuelve al equipo."),
            _o("captura", "Captura extra", 5, 16, "Pidgey",
               "Una captura más en la zona que elijas."),
        ]
    return [
        _o("p_nada", "Nada", 22, 568, "Trubbish", "Te libras esta vez."),
        _o("p_objeto", "Pierdes un objeto", 14, 215, "Sneasel",
           "Pierdes el objeto equipado de un Pokémon (lo elige el ganador)."),
        _o("p_curas", "Sin curas", 14, 213, "Shuckle",
           "En el siguiente combate no puedes usar objetos de curación."),
        _o("p_nivel", "−1 nivel de cap", 12, 79, "Slowpoke",
           "En el siguiente combate tu level cap baja un nivel."),
        _o("p_pc", "Pokémon al PC", 12, 137, "Porygon",
           "Un Pokémon de tu equipo (lo elige el ganador) va al PC hasta el siguiente gimnasio."),
        _o("p_equipo", "El rival elige tu equipo", 10, 97, "Hypno",
           "El ganador elige tu equipo para el siguiente combate."),
        _o("p_dinero", "Mitad del dinero", 12, 53, "Persian", "Pierdes la mitad de tu dinero."),
        _o("p_liberar", "Liberar un Pokémon", 4, 292, "Shedinja",
           "Liberas un Pokémon de tu caja (lo elige el ganador)."),
    ]


# --- guardado ----------------------------------------------------------------------------
def _store(config: Config) -> dict:
    return config.data.setdefault("ruleta", {})


def load(config: Config, wheel: str) -> list[Option]:
    saved = _store(config).get(wheel)
    if not saved:
        return default_options(wheel)
    out = []
    fields = set(Option.__dataclass_fields__)
    for d in saved:
        try:
            out.append(Option(**{k: v for k, v in d.items() if k in fields}))
        except TypeError:
            continue
    return out or default_options(wheel)


def save(config: Config, wheel: str, options: list[Option]):
    _store(config)[wheel] = [asdict(o) for o in options]
    config.save()


def reset(config: Config, wheel: str) -> list[Option]:
    _store(config).pop(wheel, None)
    config.save()
    return default_options(wheel)


def new_custom(name: str = "Nueva opción", weight: float = 5.0) -> Option:
    return Option(name=name, weight=weight, custom=True)


# --- probabilidades y casillas -------------------------------------------------------------
def active(options: list[Option]) -> list[Option]:
    return [o for o in options if o.weight > 0]


def probabilities(options: list[Option]) -> list[float]:
    total = sum(max(0.0, o.weight) for o in options)
    return [max(0.0, o.weight) / total if total else 0.0 for o in options]


def slot_count(n_options: int) -> int:
    """Número de casillas: 36 normalmente (10° cada una); con muchas opciones, el doble de
    opciones (hasta 72) para que todas tengan sitio."""
    return 36 if n_options <= 18 else min(72, n_options * 2)


def build_slots(options: list[Option], n: int | None = None) -> list[int]:
    """Lista con el índice de opción (dentro de `options`) de cada casilla.

    Cada opción con peso > 0 recibe al menos una casilla; el resto se reparte por el
    método del mayor resto. Luego se intercalan para que las de una misma opción queden
    separadas por toda la rueda (no todas juntas).
    """
    idx = [i for i, o in enumerate(options) if o.weight > 0]
    if not idx:
        return []
    n = n or slot_count(len(idx))
    n = max(n, len(idx))
    total = sum(options[i].weight for i in idx)
    counts = {i: 1 for i in idx}
    remaining = n - len(idx)
    if remaining > 0:
        ideal = {i: options[i].weight / total * n - 1 for i in idx}   # lo que falta a cada una
        base = {i: max(0, int(ideal[i])) for i in idx}
        while sum(base.values()) > remaining:                       # por si acaso
            big = max(base, key=lambda i: base[i])
            base[big] -= 1
        for i in idx:
            counts[i] += base[i]
        left = remaining - sum(base.values())
        order = sorted(idx, key=lambda i: (ideal[i] - base[i]), reverse=True)
        for i in order[:left]:
            counts[i] += 1
    # intercalar: cada casilla k de la opción i va a la «posición ideal» (k + 0.5) / c_i
    keyed = []
    for i in idx:
        c = counts[i]
        phase = (zlib.crc32(options[i].id.encode()) % 1000) / 1000 / c   # desfase estable
        for k in range(c):
            keyed.append(((k + 0.5) / c + phase) % 1.0)
            keyed[-1] = (keyed[-1], i)
    keyed.sort()
    slots = [i for _, i in keyed]
    # evitar dos casillas seguidas iguales cuando se pueda
    for _ in range(3):
        changed = False
        for k in range(len(slots)):
            nxt = (k + 1) % len(slots)
            if slots[k] == slots[nxt]:
                for j in range(len(slots)):
                    a, b = (j - 1) % len(slots), (j + 1) % len(slots)
                    if slots[j] != slots[k] and slots[a] != slots[k] and slots[b] != slots[k] \
                            and slots[(nxt + 1) % len(slots)] != slots[j]:
                        slots[nxt], slots[j] = slots[j], slots[nxt]
                        changed = True
                        break
        if not changed:
            break
    return slots


def pick(options: list[Option], rng: random.Random | None = None) -> int:
    """Índice de la opción ganadora según los porcentajes exactos."""
    rng = rng or random.SystemRandom()
    weights = [max(0.0, o.weight) for o in options]
    if not any(weights):
        raise ValueError("No hay opciones con probabilidad")
    return rng.choices(range(len(options)), weights=weights, k=1)[0]


# --- historial ----------------------------------------------------------------------------
def add_history(config: Config, wheel: str, option: Option) -> str:
    """Apunta la tirada y devuelve su id (para marcarla luego como aplicada)."""
    hist = _store(config).setdefault("historial", [])
    entry_id = uuid.uuid4().hex[:10]
    hist.insert(0, {"id": entry_id, "wheel": wheel, "name": option.name, "pokemon": option.pokemon,
                    "shiny": option.shiny, "time": datetime.now().isoformat(timespec="seconds")})
    del hist[MAX_HISTORY:]
    config.save()
    return entry_id


def mark_applied(config: Config, entry_id: str, message: str, game_title: str = ""):
    for h in _store(config).get("historial", []):
        if h.get("id") == entry_id:
            h["applied"] = message
            if game_title:
                h["game"] = game_title
            config.save()
            return


def history(config: Config) -> list[dict]:
    return list(_store(config).get("historial", []))


def clear_history(config: Config):
    _store(config)["historial"] = []
    config.save()


# --- movimiento de la rueda -----------------------------------------------------------------
# Arranca en un momento y frena durante casi toda la tirada: las últimas casillas pasan de una
# en una. Son fórmulas exactas para saber de antemano cuándo pasa cada casilla (el sonido).
RAMP = 0.06                                  # parte del tiempo que dura el arranque
_AREA = RAMP / 2 + (1 - RAMP) / 3


def spin_progress(t: float) -> float:
    """Parte del recorrido (0…1) hecha cuando ha pasado la parte `t` (0…1) del tiempo."""
    t = min(1.0, max(0.0, t))
    if t < RAMP:
        return t * t / (2 * RAMP) / _AREA
    return 1 - (1 - RAMP) / 3 * ((1 - t) / (1 - RAMP)) ** 3 / _AREA


def spin_time(p: float) -> float:
    """La inversa de `spin_progress`."""
    p = min(1.0, max(0.0, p))
    if p < RAMP / 2 / _AREA:
        return (p * _AREA * 2 * RAMP) ** 0.5
    return 1 - (1 - RAMP) * ((1 - p) * _AREA * 3 / (1 - RAMP)) ** (1 / 3)


def crossings(start: float, end: float, n: int) -> list[float]:
    """En qué parte del tiempo (0…1) pasa bajo el puntero cada borde entre casillas al girar
    de `start` a `end` grados una rueda de `n` casillas."""
    w = 360.0 / n
    first, last = math.floor(start / w - 0.5) + 1, math.ceil(end / w - 0.5)
    return [spin_time(((m + 0.5) * w - start) / (end - start)) for m in range(first, last)]
