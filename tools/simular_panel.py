"""El panel de locke sin emulador, con sucesos de mentira. No lee ni guarda ninguna partida.

    python tools/simular_panel.py [--caso normal] [--ancho 480] [--alto 1013]
    python tools/simular_panel.py --fotos CARPETA     una imagen de cada caso y tamaño
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QTimer                                                   # noqa: E402
from PySide6.QtWidgets import (QApplication, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout,      # noqa: E402
                               QWidget)

from pokedex.panel import simulator, store                                                 # noqa: E402
from pokedex.panel.state import ALIVE, FAINTED, FALLEN, TEAM_MAX                                # noqa: E402
from pokedex.ui import theme                                                        # noqa: E402
from pokedex.ui.panel_sheets import PanelView                                       # noqa: E402
from pokedex.ui.widgets import Combo, button                                        # noqa: E402

PREFS = dict(store.DEFAULTS)
SIZES = ((480, 1013), (435, 613), (480, 570), (320, 940), (320, 520), (44, 940))


class Bench(QWidget):
    """A la izquierda, lo que haría el lector automático; a la derecha, el panel."""

    def __init__(self, case: str, w: int, h: int):
        super().__init__()
        self.setWindowTitle("Simulador del panel de locke")
        lay = QHBoxLayout(self)
        side = QVBoxLayout()
        cases = Combo()
        cases.addItems(simulator.CASES)
        cases.setCurrentText(case)
        cases.currentTextChanged.connect(lambda c: self.view.set_run(simulator.demo(c)))
        side.addWidget(cases)
        self.steps = (("Sube de nivel", self.level),
                      ("Sube todo el equipo", self.levels),
                      ("Captura: al equipo", self.catch),
                      ("Captura: al PC", self.catch_to_pc),
                      ("Evoluciona", self.evolve),
                      ("Medalla o prueba", self.medal),
                      ("Se debilita uno", lambda: self.team(FAINTED, 1)),
                      ("Cae uno", self.fall),
                      ("Del equipo al PC", self.store),
                      ("Del PC al equipo", self.withdraw),
                      ("Una vida menos", lambda: self.lives(-1)),
                      ("Una vida más", lambda: self.lives(1)),
                      ("Derrota completa", lambda: self.send({"tipo": "derrota"})),
                      ("Supera la Liga", self.league))
        grid = QGridLayout()
        for i, (text, fn) in enumerate((*self.steps,
                                        ("10 vidas más", lambda: self.lives(10)),
                                        ("Se debilitan todos", lambda: self.team(FAINTED, 6)),
                                        ("Se curan todos", lambda: self.team(ALIVE, 6)),
                                        ("Algo al azar", self.any))):
            b = button(text)
            b.clicked.connect(lambda _=False, f=fn: f())
            grid.addWidget(b, i // 2, i % 2)
        side.addLayout(grid)
        show = button("Verlo todo, seguido", variant="primary")
        show.clicked.connect(self.tour)
        side.addWidget(show)
        self.guide = QTimer(self, interval=200)
        self.guide.timeout.connect(self._next_step)
        go = button("Al azar, sin parar")
        self.clock = QTimer(self, interval=1200)
        self.clock.timeout.connect(self.any)
        go.clicked.connect(lambda: self.clock.stop() if self.clock.isActive() else self.clock.start())
        side.addWidget(go)
        self.last = QLabel(wordWrap=True)
        side.addWidget(self.last)
        side.addStretch(1)
        lay.addLayout(side)
        self.view = PanelView(simulator.demo(case), dict(PREFS))
        self.view.setFixedSize(w, h)
        lay.addWidget(self.view)

    @property
    def run(self):
        return self.view.run

    def send(self, event: dict | None):
        if event:
            done = self.run.apply(event, "auto")
            self.last.setText(f"{event}\n→ {self.run.s['ultimo']['texto'] if done else 'sin cambios'}")

    def team(self, to: str, how_many: int):
        for m in [m for m in self.run.s["equipo"] if m["estado"]["valor"] not in (to, "caido")][:how_many]:
            self.send({"tipo": "estado", "pokemon": m["id"], "estado": to})

    def level(self):
        up = [m for m in self.run.s["equipo"] if m["estado"]["valor"] != "caido"]
        if up:
            m = min(up, key=lambda m: m["nivel"]["valor"])
            self.send({"tipo": "datos", "pokemon": m["id"], "nivel": m["nivel"]["valor"] + 1})

    def medal(self):
        nxt = self.run.next_gym()
        if nxt:
            self.send({"tipo": "medalla", "gimnasio": nxt[0]})

    def levels(self):
        with self.run.together():                       # como lo cuenta el juego: todos a la vez
            for m in self.run.s["equipo"]:
                if m["estado"]["valor"] != FALLEN:
                    self.send({"tipo": "datos", "pokemon": m["id"], "nivel": m["nivel"]["valor"] + 1})

    def _new(self) -> dict:
        return {"especie": random.randrange(1, 387), "nivel": random.randint(5, 40),
                "ref": f"{random.getrandbits(32):08X}"}

    def catch(self):
        if len(self.run.s["equipo"]) >= TEAM_MAX:       # sin celebrarlo: es solo para hacer sitio
            last = self.run.s["equipo"][-1]
            with self.run.together("configuracion"):
                self.run.apply({"tipo": "quita", "pokemon": last["id"]}, "auto")
        self.send({"tipo": "entra", **self._new()})

    def catch_to_pc(self):
        self.send({"tipo": "guarda", **self._new()})

    def evolve(self):
        up = [m for m in self.run.s["equipo"] if m["estado"]["valor"] == ALIVE]
        if up:
            m = up[0]
            self.send({"tipo": "datos", "pokemon": m["id"], "especie": m["especie"]["valor"] % 386 + 1})

    def fall(self):
        up = [m for m in self.run.s["equipo"] if m["estado"]["valor"] != FALLEN]
        if up:
            self.send({"tipo": "cae", "pokemon": up[-1]["id"]})

    def store(self):
        up = [m for m in self.run.s["equipo"] if m["estado"]["valor"] != FALLEN]
        if up:
            self.send({"tipo": "reserva", "pokemon": up[0]["id"]})

    def withdraw(self):
        if self.run.s["reserva"]:
            self.send({"tipo": "entra", "de_reserva": self.run.s["reserva"][-1]["id"]})

    def lives(self, by: int):
        self.send({"tipo": "vida", "cambio": by})

    def league(self):
        i = next((i for i, g in enumerate(self.run.s["gimnasios"]) if g["tipo"] == "liga"), None)
        if i is not None:
            self.send({"tipo": "medalla", "gimnasio": i, "conseguida": False})
            self.send({"tipo": "medalla", "gimnasio": i})

    def tour(self):
        """Una detrás de otra, cada una cuando acaba la anterior."""
        self.clock.stop()
        self.view.set_run(simulator.demo())
        self.left = [fn for _, fn in self.steps]
        self.guide.start()

    def _next_step(self):
        if self.view.board.moment:
            return
        if self.left:
            self.left.pop(0)()
        else:
            self.guide.stop()

    def any(self):
        self.send(simulator.something(self.run))


def photos(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    for case in simulator.CASES:
        for w, h in SIZES:
            view = PanelView(simulator.demo(case), {**PREFS, "strip": w < 100})
            view.board.graves_open = case == "caidos"
            view.resize(w, h)
            view.grab().save(str(folder / f"{case}-{w}x{h}.png"))
            view.detach()
            view.deleteLater()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--caso", choices=simulator.CASES, default="normal")
    ap.add_argument("--ancho", type=int, default=480)
    ap.add_argument("--alto", type=int, default=900)
    ap.add_argument("--fotos", type=Path)
    a = ap.parse_args()
    app = QApplication(sys.argv[:1])
    theme.apply(app)
    if a.fotos:
        photos(a.fotos)
        return
    room = app.primaryScreen().availableGeometry().height() - 60        # que se vea hasta el PC de abajo
    bench = Bench(a.caso, a.ancho, min(a.alto, room))
    bench.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
