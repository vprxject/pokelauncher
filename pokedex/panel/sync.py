"""Pasa lo leído del juego a la partida de locke, con los mismos sucesos que usa el ratón.

Solo manda lo que ha cambiado. No decide quién gana entre lo leído y lo que has corregido tú: eso
lo hace `state`. Aquí se cuida lo otro: no confundir dos partidas del mismo juego, no dar por
ido a quien no se ha podido leer y no devolver al equipo a quien has quitado a mano.
"""
from __future__ import annotations

from .pkm67 import Mon, Snapshot
from .state import ALIVE, FAINTED, FALLEN, TEAM_MAX, Run
from . import games

OK, OTHER, WAIT = "ok", "otra", "espera"
BOX_LIMIT = 300          # más en las cajas la primera vez: es una partida vieja, no un locke


def trainer_text(n: int | None) -> str:
    return f"{n:08X}" if n else ""


class Sync:
    def __init__(self, run: Run):
        self.run = run
        self._last: set[str] | None = None       # quién había en el equipo la última vez
        self._wiped = False

    def take(self, snap: Snapshot) -> str:
        """Pone al día la partida de locke. Devuelve OK, OTHER (la partida del juego es de otro
        entrenador) o WAIT (este intento espera a que empieces de nuevo en el juego)."""
        s = self.run.s
        known = {m["ref"] for k in ("equipo", "reserva", "cementerio") for m in s[k] if m["ref"]}
        party = [m for m in snap.party if not m.egg]
        owners = [m.owner for m in party]
        trainer = trainer_text(snap.trainer or (max(owners, key=owners.count) if owners else None))
        if not trainer or s["terminado"]:
            return OK
        if s["anterior"] and trainer == s["anterior"]:
            return WAIT
        if s["entrenador"] and trainer != s["entrenador"] and not known & {m.ref for m in party}:
            return OTHER
        first = not s["entrenador"]
        # La primera vez se pone todo de golpe: sin celebrar medallas de hace un mes
        with self.run.together("configuracion" if first else "lectura"):
            if first:
                self.run.note(entrenador=trainer, anterior="")
            self._pair(party)
            self._leave(party)
            for m in party:
                self._enter(m)
            self._details(party)
            if snap.boxes is not None:
                self._boxes(snap.boxes, first)
            if snap.done:
                self._medals(snap.done)
            self._wipe(party)
        self._last = {m.ref for m in party}
        return OK

    def use_this(self, trainer: str = ""):
        """«Es la misma»: la partida que hay en el juego es la de este locke."""
        self.run.note(entrenador=trainer, anterior="")
        self._last = None

    # --- partes
    def _by_ref(self, where: str) -> dict[str, dict]:
        return {m["ref"]: m for m in self.run.s[where] if m["ref"]}

    def _pair(self, party: list[Mon]):
        """Reconoce a los que apuntaste a mano: misma especie y mote, o la única de esa especie."""
        s = self.run.s
        known = {r for k in ("equipo", "reserva", "cementerio") for r in self._by_ref(k)}
        for m in party:
            if m.ref in known:
                continue
            free = [x for k in ("equipo", "reserva", "cementerio") for x in s[k]
                    if not x["ref"] and x["especie"]["valor"] == m.dex]
            same = [x for x in free if x["mote"]["valor"].lower() == m.nick.lower()]
            hit = same[0] if same else free[0] if len({x["id"] for x in free}) == 1 and \
                sum(p.dex == m.dex for p in party) == 1 else None
            if hit:
                self.run.apply({"tipo": "vincula", "pokemon": hit["id"], "ref": m.ref}, "auto")

    def _leave(self, party: list[Mon]):
        now = {m.ref for m in party}
        s = self.run.s
        for ref, m in self._by_ref("equipo").items():
            if ref not in now and (self._last is None or ref in self._last):
                kind = "quita" if m["estado"]["valor"] == FALLEN else "reserva"
                self.run.apply({"tipo": kind, "pokemon": m["id"]}, "auto")
        self.run.note(apartados=[r for r in s["apartados"] if r in now])

    def _enter(self, m: Mon):
        s = self.run.s
        if m.ref in self._by_ref("equipo") or m.ref in s["apartados"]:
            return
        stored = self._by_ref("reserva").get(m.ref)
        grave = self._by_ref("cementerio").get(m.ref)
        if len(s["equipo"]) >= TEAM_MAX:
            # En el juego no caben más de seis: sobra uno apuntado a mano que ahí no está
            extra = next((x for x in s["equipo"] if not x["ref"]), None)
            if extra is None:
                return
            kind = "quita" if extra["estado"]["valor"] == FALLEN else "reserva"
            self.run.apply({"tipo": kind, "pokemon": extra["id"]}, "auto")
        self.run.apply({"tipo": "entra", "de_reserva": stored["id"]} if stored
                       else {"tipo": "entra", "del_cementerio": grave["id"]} if grave
                       else {"tipo": "entra", **self._data(m)}, "auto")

    @staticmethod
    def _data(m: Mon) -> dict:
        return {"especie": m.dex, "mote": m.nick, "nivel": m.level, "ref": m.ref,
                "variocolor": m.shiny, "ruta": m.place}

    def _details(self, party: list[Mon]):
        team = self._by_ref("equipo")
        for m in party:
            x = team.get(m.ref)
            if x is None:
                continue
            new = {"especie": m.dex, "mote": m.nick, "nivel": m.level}
            if any(x[k].get("auto") != v for k, v in new.items()) or x["variocolor"] != m.shiny:
                self.run.apply({"tipo": "datos", "pokemon": x["id"], **new, "variocolor": m.shiny}, "auto")
            if m.hp is not None:
                now = ALIVE if m.hp else FAINTED
                if x["estado"].get("auto") != now:
                    self.run.apply({"tipo": "estado", "pokemon": x["id"], "estado": now}, "auto")
        team = self._by_ref("equipo")
        order = [team[m.ref]["id"] for m in party if m.ref in team]
        have = [m["id"] for m in self.run.s["equipo"]]
        if order != [i for i in have if i in order] or have[:len(order)] != order:
            self.run.apply({"tipo": "orden", "pokemon": order}, "auto")

    def _boxes(self, boxes: list[Mon], first: bool):
        if first and len(boxes) > BOX_LIMIT:
            return
        known = {r for k in ("equipo", "reserva", "cementerio") for r in self._by_ref(k)}
        for m in boxes:
            if not m.egg and m.ref not in known:
                self.run.apply({"tipo": "guarda", **self._data(m)}, "auto")

    def _medals(self, done: dict[int, bool]):
        s = self.run.s
        original = games.gyms(s["juego"]["clave"])
        for i, on in done.items():
            # Si has cambiado la lista de gimnasios, solo los que siguen siendo los del juego
            if i < len(s["gimnasios"]) and i < len(original) \
                    and s["gimnasios"][i]["nombre"] == original[i]["nombre"] \
                    and s["gimnasios"][i]["conseguido"].get("auto") != on:
                self.run.apply({"tipo": "medalla", "gimnasio": i, "conseguida": on}, "auto")

    def _wipe(self, party: list[Mon]):
        hp = [m.hp for m in party]
        wiped = bool(hp) and all(h == 0 for h in hp)
        if wiped and not self._wiped and self._last is not None:
            self.run.apply({"tipo": "derrota"}, "auto")
        self._wiped = wiped
