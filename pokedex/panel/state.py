"""El estado de una partida de locke: lo único que el panel dibuja.

El panel no sabe quién escribe aquí. Hoy, tú con el ratón; mañana, el lector de partidas o el
de memoria; y ya, la ruleta y el simulador. Todos lo hacen igual: `Run.apply(suceso, origen)`.
El formato, campo a campo, está en docs/panel-automatico.md.

Un «dato» es {"valor", "origen": "manual" | "auto", "cambio": fecha} y, además:
- "auto": lo último que dijo el lector automático, aunque no se esté usando;
- "fijado": True si lo has corregido tú. Entonces manda lo tuyo hasta que lo sueltes.
"""
from __future__ import annotations

import contextlib
import copy
import uuid
from datetime import datetime

from . import games

VERSION = 1
TEAM_MAX = 6
UNDO_MAX = 50
LIVES_MAX = 9999
KINDS = {"nuzlocke": "Nuzlocke", "randomlocke": "Randomlocke", "reto": "Reto entre dos",
         "personalizado": "Personalizado"}
LIFE_MODES = {"caido": "Cada Pokémon caído", "derrota": "Cada derrota completa"}
ALIVE, FAINTED, FALLEN = "vivo", "debilitado", "caido"
SERIOUS = {"estado", "cae", "derrota", "vida", "medalla", "ruleta"}   # se deshacen vengan de donde vengan
RULES = {
    "nuzlocke": ["Solo la primera captura de cada ruta", "Mote a todos los Pokémon",
                 "No pasar del límite de nivel", "Un Pokémon debilitado no vuelve"],
    "randomlocke": ["Solo la primera captura de cada ruta", "Mote a todos los Pokémon",
                    "No pasar del límite de nivel", "Un Pokémon debilitado no vuelve"],
    "reto": ["Solo la primera captura de cada ruta", "No pasar del límite de nivel",
             "Quien gana y quien pierde giran la ruleta"],
    "personalizado": [],
}


class StateError(Exception):
    """El archivo no se puede usar (dañado o de una versión más nueva)."""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:8]


# --- datos con origen ---------------------------------------------------------------------
def fact(value, origin: str = "manual") -> dict:
    d = {"valor": value, "origen": origin, "cambio": now()}
    if origin == "auto":
        d["auto"] = value
    return d


def put(d: dict, value, origin: str = "manual") -> bool:
    """Escribe en un dato respetando las correcciones. Devuelve si ha cambiado lo que se ve."""
    if origin == "auto":
        d["auto"] = value
        if d.get("fijado"):
            return False
    elif "auto" in d and value != d["auto"]:
        d["fijado"] = True                    # contradice al lector: es una corrección
    changed = d["valor"] != value
    if changed or d["origen"] != origin:
        d.update(valor=value, origen=origin, cambio=now())
    return changed


def mark(d: dict, value, origin: str) -> bool:
    """Como `put`, para lo que el lector no lee sino que se deduce (vidas, contadores…): no hay
    un valor automático al que volver, así que no se fija."""
    changed = d["valor"] != value
    if changed:
        d.update(valor=value, origen=origin, cambio=now())
    return changed


def release(d: dict) -> bool:
    """Suelta una corrección: vuelve a mandar lo automático."""
    d.pop("fijado", None)
    return "auto" in d and put(d, d["auto"], "auto")


# --- crear --------------------------------------------------------------------------------
def new_state(game_id: str, key: str | None, title: str, platform: str,
              kind: str = "nuzlocke", percent: int = 0) -> dict:
    t = now()
    return {
        "version": VERSION, "id": new_id(), "nombre": "", "creado": t, "cambiado": t,
        "terminado": False,
        "juego": {"id": game_id, "clave": key or "", "titulo": title, "consola": platform},
        "tipo": kind,
        "reglas": [{"texto": r, "activa": True} for r in RULES[kind]],
        "vidas": {"total": 5, "modo": "caido", "quedan": fact(5)},
        "gimnasios": [new_gym(g) for g in games.gyms(key, percent)],
        # `niveles`: el cambio de nivel del randomizado que ya llevan los límites
        "limite": {"extra": 0, "niveles": percent},
        "equipo": [], "reserva": [], "cementerio": [], "capturas": [], "dudas": [],
        "contadores": {"intentos": fact(1), "derrotas": fact(0)},
        "rival": {"nombre": "", "ganados": 0, "perdidos": 0},
        "ruleta": None, "confirmar_solo": False, "ultimo": None,
        # Para el lector: de qué entrenador es la partida del juego, cuál no hay que leer (la del
        # intento anterior) y qué Pokémon has quitado tú aunque sigan en el equipo del juego
        "entrenador": "", "anterior": "", "apartados": [],
    }


def new_gym(g: dict) -> dict:
    return {"nombre": g.get("nombre", ""), "lugar": g.get("lugar", ""),
            "limite": g.get("limite", 0), "tipo": g.get("tipo", "gimnasio"),
            "imagen": "", "conseguido": fact(False)}


def new_mon(dex: int, nick: str = "", level: int = 5, origin: str = "manual", ref: str = "") -> dict:
    """`ref`: cómo reconoce el lector automático a este Pokémon (su PID, por ejemplo)."""
    return {"id": new_id(), "ref": ref, "especie": fact(dex, origin), "mote": fact(nick, origin),
            "nivel": fact(level, origin), "estado": fact(ALIVE, origin), "variocolor": False}


# --- comprobar y reparar --------------------------------------------------------------------
def _num(v, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(v)))
    except (TypeError, ValueError, OverflowError):
        return default


def _fact(raw, default, check) -> dict:
    if not isinstance(raw, dict) or "valor" not in raw:
        return fact(default)
    d = {"valor": check(raw["valor"]), "origen": "auto" if raw.get("origen") == "auto" else "manual",
         "cambio": str(raw.get("cambio") or now())}
    if "auto" in raw:
        d["auto"] = check(raw["auto"])
        if raw.get("fijado") is True:
            d["fijado"] = True
    return d


def _dicts(v) -> list[dict]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _text(v, size: int = 60) -> str:
    return v[:size] if isinstance(v, str) else ""


def _mon(m: dict) -> dict:
    return {"id": _text(m.get("id")) or new_id(), "ref": _text(m.get("ref")),
            "especie": _fact(m.get("especie"), 0, lambda v: _num(v, 0, 99999, 0)),
            "mote": _fact(m.get("mote"), "", lambda v: _text(v, 24)),
            "nivel": _fact(m.get("nivel"), 1, lambda v: _num(v, 1, 100, 1)),
            "estado": _fact(m.get("estado"), ALIVE,
                            lambda v: v if v in (ALIVE, FAINTED, FALLEN) else ALIVE),
            "variocolor": bool(m.get("variocolor"))}


def clean(raw) -> dict:
    """Devuelve un estado completo y coherente a partir de lo que haya en el archivo.

    Lo que falta se rellena y lo que no tiene sentido se corrige, sin perder el resto."""
    if not isinstance(raw, dict) or not isinstance(raw.get("version"), int):
        raise StateError("El archivo no es una partida de locke.")
    if raw["version"] > VERSION:
        raise StateError("Esta partida de locke se hizo con una versión más nueva de PokeLauncher. "
                         "Actualízalo para abrirla.")
    g = raw.get("juego") if isinstance(raw.get("juego"), dict) else {}
    kind = raw.get("tipo") if raw.get("tipo") in KINDS else "personalizado"
    s = new_state(_text(g.get("id"), 200), _text(g.get("clave")), _text(g.get("titulo"), 80),
                  _text(g.get("consola")), kind)
    for k in ("id", "nombre", "creado", "cambiado"):
        s[k] = _text(raw.get(k)) or s[k]
    s["terminado"], s["confirmar_solo"] = bool(raw.get("terminado")), bool(raw.get("confirmar_solo"))
    if isinstance(raw.get("reglas"), list):
        s["reglas"] = [{"texto": _text(r.get("texto"), 120), "activa": bool(r.get("activa", True))}
                       for r in _dicts(raw["reglas"]) if _text(r.get("texto"))]
    v = raw.get("vidas") if isinstance(raw.get("vidas"), dict) else {}
    total = _num(v.get("total"), 1, LIVES_MAX, 5)
    s["vidas"] = {"total": total, "modo": v.get("modo") if v.get("modo") in LIFE_MODES else "caido",
                  "quedan": _fact(v.get("quedan"), total, lambda x: _num(x, 0, total, total))}
    if isinstance(raw.get("gimnasios"), list):
        s["gimnasios"] = []
        for x in _dicts(raw["gimnasios"])[:games.MAX_GYMS + 1]:
            gym = new_gym({"nombre": _text(x.get("nombre")), "lugar": _text(x.get("lugar")),
                           "limite": _num(x.get("limite"), 0, 100, 0),
                           "tipo": _text(x.get("tipo")) or "gimnasio"})
            gym["imagen"] = _text(x.get("imagen"), 200)
            gym["conseguido"] = _fact(x.get("conseguido"), False, bool)
            s["gimnasios"].append(gym)
    lim = raw.get("limite") if isinstance(raw.get("limite"), dict) else {}
    s["limite"] = {"extra": _num(lim.get("extra"), -99, 99, 0),
                   "niveles": _num(lim.get("niveles"), -50, 100, 0)}
    s["equipo"] = [_mon(m) for m in _dicts(raw.get("equipo"))][:TEAM_MAX]
    s["reserva"] = [_mon(m) for m in _dicts(raw.get("reserva"))]
    s["cementerio"] = [{**_mon(m), "donde": _text(m.get("donde")), "cuando": _text(m.get("cuando"))}
                       for m in _dicts(raw.get("cementerio"))]
    s["capturas"] = [{"ruta": _text(c.get("ruta")), "especie": _num(c.get("especie"), 0, 99999, 0),
                      "mote": _text(c.get("mote"), 24), "lograda": bool(c.get("lograda", True))}
                     for c in _dicts(raw.get("capturas"))]
    team = {m["id"] for m in s["equipo"]}
    s["dudas"] = [d for d in raw.get("dudas") or [] if isinstance(d, str) and d in team] \
        if isinstance(raw.get("dudas"), list) else []
    c = raw.get("contadores") if isinstance(raw.get("contadores"), dict) else {}
    s["contadores"] = {"intentos": _fact(c.get("intentos"), 1, lambda x: _num(x, 1, 9999, 1)),
                       "derrotas": _fact(c.get("derrotas"), 0, lambda x: _num(x, 0, 9999, 0))}
    r = raw.get("rival") if isinstance(raw.get("rival"), dict) else {}
    s["rival"] = {"nombre": _text(r.get("nombre"), 24), "ganados": _num(r.get("ganados"), 0, 999, 0),
                  "perdidos": _num(r.get("perdidos"), 0, 999, 0)}
    if isinstance(raw.get("ruleta"), dict) and _text(raw["ruleta"].get("nombre")):
        s["ruleta"] = {k: _text(raw["ruleta"].get(k)) for k in ("nombre", "rueda", "cuando")}
    s["entrenador"], s["anterior"] = _text(raw.get("entrenador")), _text(raw.get("anterior"))
    if isinstance(raw.get("apartados"), list):
        s["apartados"] = [_text(x) for x in raw["apartados"] if _text(x)]
    if isinstance(raw.get("ultimo"), dict):
        s["ultimo"] = {k: _text(raw["ultimo"].get(k), 120) for k in ("tipo", "texto", "origen", "cuando")}
    return s


# --- leer ------------------------------------------------------------------------------------
def name_of(m: dict) -> str:
    return m["mote"]["valor"] or games.species_name(m["especie"]["valor"]) or "Sin nombre"


# --- una partida de locke abierta ----------------------------------------------------------------
class Run:
    """Estado vivo: aplica sucesos, avisa a quien escuche y sabe deshacer lo que haces a mano."""

    def __init__(self, state: dict, save=None):
        self.s = state
        self._save = save                       # guardar(estado); lo pone store.py
        self._undo: list[tuple[str, dict, dict]] = []      # (qué pasó, cómo estaba, suceso)
        self.listeners: list = []               # f(suceso) después de cada cambio
        self._held: str | None = None           # dentro de `together`: tipo del aviso final
        self._pending = False

    # --- consultas
    def mon(self, mid: str) -> dict | None:
        return next((m for m in self.s["equipo"] if m["id"] == mid), None)

    @property
    def lives(self) -> int:
        return self.s["vidas"]["quedan"]["valor"]

    @property
    def medals(self) -> list[tuple[int, dict]]:
        return [(i, g) for i, g in enumerate(self.s["gimnasios"]) if g["tipo"] != "liga"]

    def next_gym(self) -> tuple[int, dict] | None:
        return next(((i, g) for i, g in enumerate(self.s["gimnasios"])
                     if not g["conseguido"]["valor"]), None)

    @property
    def cap(self) -> int:
        """Límite de nivel de ahora mismo; 0 = no hay."""
        nxt = self.next_gym()
        base = nxt[1]["limite"] if nxt else 0
        return max(1, min(100, base + self.s["limite"]["extra"])) if base else 0

    def over_cap(self, m: dict) -> bool:
        return bool(self.cap) and m["estado"]["valor"] != FALLEN and m["nivel"]["valor"] > self.cap

    @property
    def can_undo(self) -> str:
        """Qué se desharía («Alita sube al nivel 25») o cadena vacía."""
        return self._undo[-1][0] if self._undo else ""

    # --- cambios
    def apply(self, event: dict, origin: str = "manual") -> bool:
        """Aplica un suceso {"tipo": …}. Devuelve False si no cambia nada o no tiene sentido."""
        handler = getattr(self, "_on_" + str(event.get("tipo", "")), None)
        if handler is None:
            return False
        before = copy.deepcopy(self.s)
        try:
            text = handler(event, origin)
        except (KeyError, TypeError, ValueError, IndexError, StopIteration):
            self.s = before                     # un suceso mal formado no deja nada a medias
            return False
        if text is None:
            if self.s != before:                # p. ej. el lector dice algo que has corregido
                self._store()
            return False
        if origin == "manual" or event["tipo"] in SERIOUS:
            self._undo = [*self._undo, (text, before, {**event, "_auto": origin == "auto"})][-UNDO_MAX:]
        self.s["ultimo"] = {"tipo": event["tipo"], "texto": text, "origen": origin, "cuando": now()}
        self._store()
        self._tell({**event, "texto": text, "origen": origin})
        return True

    def undo(self) -> str:
        """Deshace lo último hecho a mano, o lo último importante detectado solo.

        Lo que el lector haya dicho después (niveles, por ejemplo) lo repetirá él."""
        if not self._undo:
            return ""
        text, before, event = self._undo.pop()
        # Lo del lector no se deshace: si no, no sabría de quién es la partida
        self.s = {**before, **{k: self.s[k] for k in ("entrenador", "anterior")}}
        if event["tipo"] == "medalla" and event.get("_auto"):
            d = self.s["gimnasios"][event["gimnasio"]]["conseguido"]
            d.update(auto=bool(event.get("conseguida", True)), fijado=True)    # la quitas tú
        m = self.mon(event.get("pokemon", ""))
        if event["tipo"] == "estado" and m:
            m["estado"]["auto"] = event["estado"]   # si no, el lector lo volvería a tumbar
        self._store()
        self._tell({"tipo": "deshacer", "texto": text, "origen": "manual"})
        return text

    def edit(self, change, text: str = "Configuración cambiada"):
        """Cambios de configuración en bloque: `change(estado)` lo modifica."""
        before = copy.deepcopy(self.s)
        change(self.s)
        self.s = clean(self.s)
        if self.s != before:
            self._undo = [*self._undo, (text, before, {"tipo": "configuracion"})][-UNDO_MAX:]
            self._store()
            self._tell({"tipo": "configuracion", "texto": text, "origen": "manual"})

    @contextlib.contextmanager
    def together(self, kind: str = "lectura"):
        """Varios sucesos seguidos como uno: se guarda y se avisa una sola vez, al final."""
        if self._held is not None:
            yield
            return
        self._held, self._pending = kind, False
        try:
            yield
        finally:
            self._held = None
            if self._pending:
                self._store()
                self._tell({"tipo": kind, "texto": "", "origen": "auto"})

    def note(self, **values):
        """Apunta datos del lector (entrenador, apartados…), que no son sucesos ni se deshacen."""
        if any(self.s[k] != v for k, v in values.items()):
            self.s.update(values)
            self._store()

    def follow_levels(self, percent: int):
        """Pone los límites como los deja el randomizado de esta ROM. Lo cambiado a mano se queda."""
        was = self.s["limite"]["niveles"]
        if was == percent:
            return
        key = self.s["juego"]["clave"]
        for g, old, new in zip(self.s["gimnasios"], games.gyms(key, was), games.gyms(key, percent)):
            if g["nombre"] == old["nombre"] and g["limite"] == old["limite"]:
                g["limite"] = new["limite"]
        self.s["limite"]["niveles"] = percent
        self._store()

    def _store(self):
        if self._held is not None:
            self._pending = True
            return
        self.s["cambiado"] = now()
        if self._save:
            self._save(self.s)

    def _tell(self, event: dict):
        if self._held is not None:
            return
        for f in list(self.listeners):
            f(event)

    # --- sucesos: cada uno devuelve el texto de lo ocurrido, o None si no ha pasado nada
    def _need(self, e: dict) -> dict:
        m = self.mon(e["pokemon"])
        if m is None:
            raise KeyError(e["pokemon"])
        return m

    def _lose_life(self, origin: str):
        left = self.s["vidas"]["quedan"]
        mark(left, max(0, left["valor"] - 1), origin)

    def _on_entra(self, e, origin):
        """Un Pokémon nuevo en el equipo (o uno que vuelve: "de_reserva" o "del_cementerio")."""
        if len(self.s["equipo"]) >= TEAM_MAX:
            return None
        back = e.get("de_reserva")
        if back:
            m = next(m for m in self.s["reserva"] if m["id"] == back)
            self.s["reserva"].remove(m)
            if m["ref"] in self.s["apartados"]:
                self.s["apartados"].remove(m["ref"])
        elif e.get("del_cementerio"):               # lo llevas otra vez contigo, pero sigue caído
            grave = next(m for m in self.s["cementerio"] if m["id"] == e["del_cementerio"])
            if self.mon(grave["id"]):
                return None
            m = {k: copy.deepcopy(v) for k, v in grave.items() if k not in ("donde", "cuando")}
        else:
            m = _mon(new_mon(int(e.get("especie") or 0), _text(e.get("mote"), 24),
                             _num(e.get("nivel"), 1, 100, 5), origin, _text(e.get("ref"))))
            m["variocolor"] = bool(e.get("variocolor"))
            if _text(e.get("ruta")):
                self._capture(e["ruta"], m["especie"]["valor"], m["mote"]["valor"], True)
        self.s["equipo"].append(m)
        return f"{name_of(m)} entra en el equipo"

    def _put_aside(self, m: dict, origin: str):
        if origin == "manual" and m["ref"]:
            self.s["apartados"].append(m["ref"])        # el lector no lo vuelve a meter

    def _on_reserva(self, e, origin):
        m = self._need(e)
        if m["estado"]["valor"] == FALLEN:
            return None
        self.s["equipo"].remove(m)
        self._put_aside(m, origin)
        self._drop_doubt(m)
        self.s["reserva"].append(m)
        return f"{name_of(m)} se queda en el PC"

    def _on_guarda(self, e, origin):
        """Un Pokémon que el lector ve en las cajas y no conocíamos: va derecho a la reserva."""
        m = _mon(new_mon(int(e.get("especie") or 0), _text(e.get("mote"), 24),
                         _num(e.get("nivel"), 1, 100, 5), origin, _text(e.get("ref"))))
        m["variocolor"] = bool(e.get("variocolor"))
        self.s["reserva"].append(m)
        if _text(e.get("ruta")):
            self._capture(e["ruta"], m["especie"]["valor"], m["mote"]["valor"], True)
        return f"{name_of(m)} va al PC"

    def _on_vincula(self, e, _origin):
        """El lector reconoce a uno apuntado a mano: a partir de ahora lo sigue por su `ref`."""
        m = next(m for k in ("equipo", "reserva", "cementerio") for m in self.s[k]
                 if m["id"] == e["pokemon"])
        for k in ("equipo", "cementerio"):              # uno caído puede estar en los dos sitios
            for x in self.s[k]:
                if x["id"] == m["id"]:
                    x["ref"] = _text(e["ref"])
        m["ref"] = _text(e["ref"])
        return None

    def _on_orden(self, e, _origin):
        """El orden del equipo en el juego: {"pokemon": [ids]}. Los que no salgan, al final."""
        at = {mid: i for i, mid in enumerate(e["pokemon"])}
        self.s["equipo"].sort(key=lambda m: at.get(m["id"], len(at)))
        return None

    def _on_quita(self, e, origin):
        """Deja libre su hueco. Si había caído, sigue en el cementerio."""
        m = self._need(e)
        self.s["equipo"].remove(m)
        self._put_aside(m, origin)
        self._drop_doubt(m)
        return f"{name_of(m)} deja el equipo"

    def _on_datos(self, e, origin):
        """Mote, especie, nivel o si es variocolor, los que vengan."""
        m = self._need(e)
        was, old = name_of(m), m["nivel"]["valor"]
        changed = [k for k, v in (("especie", lambda: _num(e["especie"], 0, 99999, 0)),
                                  ("mote", lambda: _text(e["mote"], 24)),
                                  ("nivel", lambda: _num(e["nivel"], 1, 100, 1)))
                   if k in e and put(m[k], v(), origin)]
        if "variocolor" in e and bool(e["variocolor"]) != m["variocolor"]:
            m["variocolor"] = not m["variocolor"]
            changed.append("variocolor")
        if not changed:
            return None
        if origin == "auto" and "especie" in changed and games.species_name(m["especie"]["valor"]):
            return f"{was} ahora es {games.species_name(m['especie']['valor'])}"
        if changed == ["variocolor"]:
            return f"{was} es variocolor" if m["variocolor"] else f"{was} no es variocolor"
        if changed == ["nivel"] and origin == "auto" and m["nivel"]["valor"] > old:
            return f"{was} sube al nivel {m['nivel']['valor']}"
        if changed == ["nivel"]:
            return f"{was} está al nivel {m['nivel']['valor']}"
        return f"{was} cambia sus datos"

    def _on_estado(self, e, origin):
        """Vivo o debilitado. Lo automático no da a nadie por caído: deja la pregunta hecha."""
        m = self._need(e)
        if e["estado"] not in (ALIVE, FAINTED) or m["estado"]["valor"] == FALLEN:
            return None
        if origin == "auto":
            if m["estado"].get("auto") == e["estado"]:
                return None                     # ya lo dijo: no se pregunta dos veces lo mismo
            m["estado"]["auto"] = e["estado"]
        if not mark(m["estado"], e["estado"], origin):
            return None
        if e["estado"] == ALIVE and origin == "auto":
            return f"{name_of(m)} vuelve a estar en pie"    # lo has curado: la pregunta sigue ahí
        self._drop_doubt(m)
        if e["estado"] == ALIVE:
            return f"{name_of(m)} vuelve a estar en pie"
        if origin == "auto":
            if self.s["confirmar_solo"]:
                return self._fall(m, e.get("donde", ""), origin)
            self.s["dudas"].append(m["id"])
            return f"¿Ha caído {name_of(m)}?"
        return f"{name_of(m)}, debilitado"

    def _on_sigue(self, e, _origin):
        """Respuesta a «¿Ha caído?»: no."""
        m = self._need(e)
        if m["id"] not in self.s["dudas"]:
            return None
        self._drop_doubt(m)
        return f"{name_of(m)} sigue en pie"

    def _on_cae(self, e, origin):
        m = self._need(e)
        if m["estado"]["valor"] == FALLEN:
            return None
        return self._fall(m, e.get("donde", ""), origin)

    def _fall(self, m: dict, where: str, origin: str) -> str:
        mark(m["estado"], FALLEN, origin)
        self._drop_doubt(m)
        self.s["cementerio"].insert(0, {**copy.deepcopy(m), "donde": _text(where), "cuando": now()})
        if self.s["vidas"]["modo"] == "caido":
            self._lose_life(origin)
        return f"{name_of(m)} ha caído"

    def _on_donde(self, e, _origin):
        """Dónde cayó. `pokemon` es el del cementerio."""
        grave = next(m for m in self.s["cementerio"] if m["id"] == e["pokemon"])
        if grave["donde"] == _text(e["donde"]):
            return None
        grave["donde"] = _text(e["donde"])
        return f"{name_of(grave)} cayó en {grave['donde']}" if grave["donde"] else "Lugar borrado"

    def _on_revive(self, e, origin):
        """Vuelve del cementerio (premio de la ruleta, por ejemplo). La vida no se recupera."""
        grave = next(m for m in self.s["cementerio"] if m["id"] == e["pokemon"])
        m = self.mon(e["pokemon"])
        if m is None:
            m = {k: v for k, v in grave.items() if k not in ("donde", "cuando")}
            self.s["equipo" if len(self.s["equipo"]) < TEAM_MAX else "reserva"].append(m)
        mark(m["estado"], ALIVE, origin)
        self.s["cementerio"].remove(grave)
        return f"{name_of(m)} vuelve"

    def _on_vida(self, e, origin):
        """Suma o resta vidas a mano: {"cambio": -1}. Con todas puestas, sumar añade de más."""
        v = self.s["vidas"]
        n = max(0, min(LIVES_MAX, v["quedan"]["valor"] + int(e["cambio"]))) - v["quedan"]["valor"]
        if not n:
            return None
        mark(v["quedan"], v["quedan"]["valor"] + n, origin)
        v["total"] = max(v["total"], v["quedan"]["valor"])
        return ("Una vida " if abs(n) == 1 else f"{abs(n)} vidas ") + ("más" if n > 0 else "menos")

    def _on_derrota(self, _e, origin):
        d = self.s["contadores"]["derrotas"]
        mark(d, d["valor"] + 1, origin)
        if self.s["vidas"]["modo"] == "derrota":
            self._lose_life(origin)
        return "Derrota completa"

    def _on_medalla(self, e, origin):
        """{"gimnasio": posición, "conseguida": bool}."""
        i = int(e["gimnasio"])
        if i < 0:
            raise IndexError(i)
        g = self.s["gimnasios"][i]
        on = bool(e.get("conseguida", True))
        if not put(g["conseguido"], on, origin):
            return None
        if on:
            self.s["limite"]["extra"] = 0       # «+2 niveles» y «−1 nivel» valen hasta el siguiente
        what = f"de {g['nombre']}" if g["nombre"] else \
            f"del {games.ORDINALS[min(i, 15)].lower()} gimnasio"
        if g["tipo"] == "liga":
            return "¡Liga superada!" if on else "Liga pendiente"
        if "prueba" in g["tipo"]:
            return f"{g['nombre'] or 'Prueba'}, {'superada' if on else 'pendiente'}"
        if "señorial" in g["tipo"]:
            return f"{g['nombre'] or 'Pokémon señorial'}, {'superado' if on else 'pendiente'}"
        return f"Medalla {what}" if on else f"Sin la medalla {what}"

    def _on_limite(self, e, _origin):
        """Mueve el límite hasta la siguiente medalla: {"cambio": +2}."""
        nxt = self.next_gym()
        if not nxt or not nxt[1]["limite"]:
            return None
        before = self.cap
        self.s["limite"]["extra"] += int(e["cambio"])
        if self.cap == before:
            self.s["limite"]["extra"] -= int(e["cambio"])
            return None
        return f"El límite pasa a {self.cap}"

    def _capture(self, route: str, dex: int, nick: str, done: bool):
        self.s["capturas"].insert(0, {"ruta": _text(route), "especie": dex, "mote": nick,
                                      "lograda": done})

    def _on_captura(self, e, _origin):
        """Una ruta gastada: {"ruta", "especie", "mote", "lograda"}."""
        route = _text(e["ruta"]).strip()
        if not route:
            return None
        done = bool(e.get("lograda", True))
        self._capture(route, _num(e.get("especie"), 0, 99999, 0), _text(e.get("mote"), 24), done)
        return f"Captura en {route}" if done else f"{route}, sin captura"

    def _on_borra_captura(self, e, _origin):
        i = int(e["indice"])
        if i < 0:
            raise IndexError(i)
        return f"{self.s['capturas'].pop(i)['ruta']} vuelve a estar libre"

    def _on_ruleta(self, e, _origin):
        name = _text(e["nombre"])
        if not name:
            return None
        self.s["ruleta"] = {"nombre": name, "rueda": _text(e.get("rueda")), "cuando": now()}
        return f"Ruleta: {name}"

    def _on_combate(self, e, _origin):
        """Reto entre dos: {"ganado": bool, "cambio": 1 | -1}."""
        k = "ganados" if e["ganado"] else "perdidos"
        value = max(0, self.s["rival"][k] + int(e.get("cambio", 1)))
        if value == self.s["rival"][k]:
            return None
        self.s["rival"][k] = value
        return "Combate ganado" if e["ganado"] else "Combate perdido"

    def _on_soltar(self, _e, _origin):
        """Deja de mandar lo corregido a mano: vuelve lo automático en todos los datos."""
        n = sum(1 for d in self.facts() if d.get("fijado"))
        if not n:
            return None
        for d in self.facts():
            if d.get("fijado"):
                release(d)
        return "Vuelve lo automático"

    def facts(self):
        """Los datos que un lector automático puede escribir y tú corregir."""
        s = self.s
        yield from (g["conseguido"] for g in s["gimnasios"])
        for m in s["equipo"]:
            yield from (m[k] for k in ("especie", "mote", "nivel"))

    def _drop_doubt(self, m: dict):
        if m["id"] in self.s["dudas"]:
            self.s["dudas"].remove(m["id"])
