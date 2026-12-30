"""Lo que se abre encima del tablero: menú, «Más», y la hoja de cada Pokémon.

`PanelView` junta el tablero con la hoja abierta: es lo que va dentro de la ventana del panel.
Nada de menús ni desplegables de Qt: la ventana del panel no se activa (el teclado es del
juego) y se cerrarían o se lo quitarían. Solo al pulsar en un campo de texto se pide el teclado.
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider,
                               QScrollArea, QVBoxLayout, QWidget)

from ..panel import designs, games, sonidos, watcher
from ..panel.state import FAINTED, FALLEN, KINDS, TEAM_MAX, Run, name_of
from . import panel_designs, theme
from .panel_board import LOW, Board
from .widgets import ToggleSwitch, button, icon_button, label

HIDE_KEYS = "Ctrl+Mayús+L"


class Field(QLineEdit):
    """Campo de texto: pide el teclado al pulsarlo y Escape lo devuelve."""
    wants_keyboard = Signal(object)
    escaped = Signal()

    def __init__(self, hint: str = "", value: str = "", limit: int = 60):
        super().__init__(value, placeholderText=hint)
        self.setMaxLength(limit)

    def mousePressEvent(self, e):
        if not self.hasFocus():
            self.wants_keyboard.emit(self)
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.escaped.emit()
        else:
            super().keyPressEvent(e)


class Stepper(QWidget):
    changed = Signal(int)

    def __init__(self, value: int, low: int, high: int, live: bool = False):
        """`live`: avisa de cada cambio en vez de guardarlo para luego."""
        super().__init__()
        self.value, self.low, self.high = value, low, high
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.shown = QLabel(str(value), alignment=Qt.AlignCenter)
        self.shown.setFont(theme.display_font(17))
        self.shown.setFixedWidth(48)
        for text, step in (("−", -1), ("+", 1)):
            b = button(text)
            b.setFixedSize(34, 34)
            b.setStyleSheet("padding: 0; font-size: 17px;")
            b.setAutoRepeat(not live)
            b.clicked.connect(lambda _=False, s=step: self.step(s))
            lay.addWidget(b)
            if step < 0:
                lay.addWidget(self.shown)

    def step(self, by: int):
        new = max(self.low, min(self.high, self.value + by))
        if new != self.value:
            self.value = new
            self.shown.setText(str(new))
            self.changed.emit(new)


class Choice(QWidget):
    """Dos o tres opciones a la vista, una marcada."""
    chosen = Signal(object)

    def __init__(self, options: list[tuple[object, str]], value):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.group = QButtonGroup(self)
        for key, text in options:
            b = button(text)
            b.setObjectName("StatCard")
            b.setCheckable(True)
            b.setChecked(key == value)
            b.clicked.connect(lambda _=False, k=key: self.chosen.emit(k))
            self.group.addButton(b)
            lay.addWidget(b, 1)


class Sheet(QFrame):
    """Hoja con título y botón de volver."""
    closed = Signal()
    keyboard = Signal(object)            # el campo que lo pide, o None para devolverlo

    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("Hoja")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(f"#Hoja {{ background: {theme.BG}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(10, 10, 14, 6)
        back = icon_button("chevron-left", "Volver")
        back.clicked.connect(self.closed)
        self.back = back
        head.addWidget(back)
        head.addWidget(label(title, "h2"), 1)
        lay.addLayout(head)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.scroll, 1)
        self.fresh()

    def fresh(self):
        """Vacía la hoja sin perder por dónde iba."""
        at = self.scroll.verticalScrollBar().value()
        body = QWidget()
        outer = QVBoxLayout(body)
        outer.setContentsMargins(18, 4, 18, 18)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        outer.addLayout(self.body)
        outer.addStretch(1)
        old = self.scroll.takeWidget()
        self.scroll.setWidget(body)
        if old:
            old.hide()
            old.deleteLater()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(at))

    def refresh(self, event: dict):
        """El estado ha cambiado mientras estaba abierta."""

    # --- piezas
    def title(self, text: str):
        self.body.addSpacing(6)
        self.body.addWidget(label(text, "h3"))

    def note(self, text: str):
        self.body.addWidget(label(text, "caption", wrap=True))

    def line(self, text: str, right: QWidget, tip: str = "") -> QLabel:
        row = QHBoxLayout()
        lab = label(text, wrap=True)
        lab.setToolTip(tip)
        row.addWidget(lab, 1)
        row.addWidget(right)
        self.body.addLayout(row)
        return lab

    def add(self, w: QWidget) -> QWidget:
        self.body.addWidget(w)
        return w

    def field(self, hint: str, value: str = "", limit: int = 60) -> Field:
        f = Field(hint, value, limit)
        f.wants_keyboard.connect(self.keyboard)
        f.escaped.connect(lambda: self.keyboard.emit(None))
        return f

    def action(self, text: str, fn, icon: str | None = None, variant: str | None = None, tip=""):
        b = button(text, icon, variant, tip=tip)
        b.clicked.connect(lambda _=False: fn())
        return self.add(b)


    def shiny(self, on: bool = False) -> ToggleSwitch:
        sw = ToggleSwitch()
        sw.setChecked(on)
        self.line("Variocolor", sw, "Si acabas el juego con uno en el equipo, ganas el diseño shiny del panel")
        return sw


class SpeciesField(QWidget):
    """Nombre del Pokémon con sugerencias debajo. También vale su número."""
    picked = Signal()

    def __init__(self, sheet: Sheet, dex: int = 0):
        super().__init__()
        self.dex = dex
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.edit = sheet.field("Pokémon", games.species_name(dex))
        self.edit.textEdited.connect(self._typed)
        self.edit.returnPressed.connect(self._enter)
        lay.addWidget(self.edit)
        self.options = [button("", variant="ghost") for _ in range(4)]
        for b in self.options:
            b.setStyleSheet("text-align: left;")
            b.clicked.connect(lambda _=False, b=b: self._pick(b.property("dex")))
            b.hide()
            lay.addWidget(b)

    def _typed(self, text: str):
        found = games.find_species(text, len(self.options))
        exact = [i for i in found if games.species_name(i).lower() == text.strip().lower()]
        self.dex = exact[0] if exact else 0
        for b, i in zip(self.options, found + [0] * len(self.options)):
            b.setProperty("dex", i)
            b.setText(games.species_name(i))
            b.setVisible(bool(i))

    def _enter(self):
        shown = [b.property("dex") for b in self.options if not b.isHidden()]
        self._pick(self.dex or (shown[0] if shown else 0))

    def _pick(self, dex: int):
        self.dex = dex
        if dex:
            self.edit.setText(games.species_name(dex))
        for b in self.options:
            b.hide()
        self.picked.emit()

    def result(self) -> tuple[int, str]:
        """(número, nombre escrito si no es uno conocido: hay hacks con Pokémon propios)."""
        if not self.dex:
            found = games.find_species(self.edit.text(), 1)
            plain = self.edit.text().strip()
            if found and games.species_name(found[0]).lower().startswith(plain.lower()):
                return found[0], ""
            return 0, plain
        return self.dex, ""


class AddSheet(Sheet):
    def __init__(self, run: Run):
        super().__init__("Añadir al equipo")
        self.run = run
        self.species = self.add(SpeciesField(self))
        self.nick = self.add(self.field("Mote (opcional)", limit=24))
        top = max((m["nivel"]["valor"] for m in run.s["equipo"]), default=5)
        self.level = Stepper(top, 1, 100)
        self.line("Nivel", self.level)
        self.bright = self.shiny()
        self.route = self.add(self.field("Ruta o lugar de la captura (opcional)"))
        self.go = self.action("Añadir", self.save, "plus", "primary")
        self.species.picked.connect(self.nick.setFocus)
        self.nick.returnPressed.connect(self.save)
        self.route.returnPressed.connect(self.save)
        if run.s["reserva"]:
            self.title("O tráelo del PC")
            for m in run.s["reserva"]:
                self.action(f"{name_of(m)}, nivel {m['nivel']['valor']}",
                            lambda mid=m["id"]: self._back(mid))

    def _back(self, mid: str):
        self.run.apply({"tipo": "entra", "de_reserva": mid})
        self.closed.emit()

    def save(self):
        dex, other = self.species.result()
        nick = self.nick.text().strip() or other
        if not dex and not nick:
            self.keyboard.emit(self.species.edit)
            return
        self.run.apply({"tipo": "entra", "especie": dex, "mote": nick, "nivel": self.level.value,
                        "variocolor": self.bright.isChecked(), "ruta": self.route.text().strip()})
        self.closed.emit()


class MonSheet(Sheet):
    """Todo lo de un Pokémon del equipo."""

    def __init__(self, run: Run, mid: str):
        self.run, self.m = run, run.mon(mid)
        m = self.m
        super().__init__(name_of(m))
        self.species = self.add(SpeciesField(self, m["especie"]["valor"]))
        self.nick = self.add(self.field("Mote", m["mote"]["valor"], 24))
        self.level = Stepper(m["nivel"]["valor"], 1, 100)
        self.line("Nivel", self.level)
        # Si lo sigue el lector, ya lo sabe él
        self.bright = None if m["ref"] else self.shiny(m["variocolor"])
        self.action("Guardar", self.save, "check", "primary")
        self.nick.returnPressed.connect(self.save)
        self.body.addSpacing(8)
        state = m["estado"]["valor"]
        if state == FALLEN:
            self.note("Está en el cementerio. Al quitarlo, su hueco queda libre.")
            self.action("Quitar del equipo", lambda: self._do("quita"))
            self.action("Revivir", lambda: self._do("revive"),
                        tip="Vuelve al equipo. La vida que costó no se recupera")
            return
        if state == FAINTED:
            self.action("Vuelve a estar en pie", lambda: self._do("estado", estado="vivo"))
        else:
            self.action("Marcar como debilitado", lambda: self._do("estado", estado=FAINTED),
                        tip="Sin PS, pero no cuenta como caído")
        self.action("Mandar al PC", lambda: self._do("reserva"))
        self.action("Quitar del equipo", lambda: self._do("quita"))
        self.body.addSpacing(8)
        self.where = self.add(self.field("¿Dónde ha caído? (opcional)"))
        self.where.returnPressed.connect(self._falls)
        self.action("Ha caído", self._falls, variant="danger")

    def _falls(self):
        self._do("cae", donde=self.where.text().strip())

    def _do(self, kind: str, **data):
        self.run.apply({"tipo": kind, "pokemon": self.m["id"], **data})
        self.closed.emit()

    def save(self):
        dex, other = self.species.result()
        data = {"mote": self.nick.text().strip() or other, "nivel": self.level.value}
        if dex:
            data["especie"] = dex
        if self.bright is not None:
            data["variocolor"] = self.bright.isChecked()
        self._do("datos", **data)

    def refresh(self, event):
        if self.run.mon(self.m["id"]) is None:
            self.closed.emit()


class GraveSheet(Sheet):
    def __init__(self, run: Run, mid: str):
        self.run, self.mid = run, mid
        g = next(m for m in run.s["cementerio"] if m["id"] == mid)
        super().__init__(name_of(g))
        when = _date(g["cuando"])
        self.note(f"{games.species_name(g['especie']['valor'])} de nivel {g['nivel']['valor']}. "
                  f"Cayó el {when}." if when else f"Nivel {g['nivel']['valor']}.")
        self.where = self.add(self.field("¿Dónde cayó?", g["donde"]))
        self.where.returnPressed.connect(self.save)
        self.action("Guardar", self.save, "check", "primary")
        self.body.addSpacing(8)
        self.action("Revivir", self._revive)
        self.note("Vuelve al equipo, o al PC si no hay hueco. La vida que costó no se recupera; "
                  "si ha sido un error, usa mejor Deshacer.")

    def _revive(self):
        self.run.apply({"tipo": "revive", "pokemon": self.mid})
        self.closed.emit()

    def save(self):
        self.run.apply({"tipo": "donde", "pokemon": self.mid, "donde": self.where.text().strip()})
        self.closed.emit()


class MoreSheet(Sheet):
    """Contadores, reto, ruleta, rutas y reglas."""
    export = Signal()

    def __init__(self, run: Run):
        super().__init__("Más")
        self.run = run
        self.build()

    def refresh(self, event):
        if event["origen"] != "manual" and self.route.hasFocus():
            return                                  # no se te borra lo que estás escribiendo
        self.fresh()
        self.build()

    def build(self):
        run, s = self.run, self.run.s
        do = run.apply
        self.action("Exportar equipo", self.export.emit, "copy",
                    tip="Copia el equipo para pegarlo en Pokémon Showdown")
        self.title("Contadores")
        for name, value in (("Muertes", len(s["cementerio"])),
                            ("Intentos", s["contadores"]["intentos"]["valor"])):
            n = QLabel(str(value))
            n.setFont(theme.display_font(17))
            self.line(name, n)
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        n = QLabel(str(s["contadores"]["derrotas"]["valor"]))
        n.setFont(theme.display_font(17))
        b = button("Apuntar otra")
        b.clicked.connect(lambda: do({"tipo": "derrota"}))
        lay.addWidget(b)
        lay.addSpacing(8)
        lay.addWidget(n)
        self.line("Derrotas", row, "Combates en los que ha caído todo el equipo")
        if s["tipo"] == "reto":
            self.title(f"Contra {s['rival']['nombre'] or 'tu amigo'}")
            for name, key, won in (("Combates ganados", "ganados", True),
                                   ("Combates perdidos", "perdidos", False)):
                st = Stepper(s["rival"][key], 0, 999, live=True)
                st.changed.connect(lambda v, k=key, w=won: do(
                    {"tipo": "combate", "ganado": w, "cambio": v - run.s["rival"][k]}))
                self.line(name, st)
        if s["ruleta"]:
            self.title("Última ruleta")
            self.note(f"{s['ruleta']['nombre']}, {_date(s['ruleta']['cuando'])}")
        self.title("Rutas")
        self.route = self.add(self.field("Ruta o lugar"))
        self.route.returnPressed.connect(lambda: self._route(True))
        pair = QHBoxLayout()
        for text, done in (("Capturado", True), ("Se escapó", False)):
            b = button(text)
            b.clicked.connect(lambda _=False, ok=done: self._route(ok))
            pair.addWidget(b, 1)
        self.body.addLayout(pair)
        if not s["capturas"]:
            self.note("Apunta las rutas donde ya has gastado tu captura.")
        for i, c in enumerate(s["capturas"]):
            who = c["mote"] or games.species_name(c["especie"])
            b = icon_button("x", "Borrar esta ruta de la lista")
            b.clicked.connect(lambda _=False, i=i: do({"tipo": "borra_captura", "indice": i}))
            self.line(c["ruta"] + (f": {who}" if who else "" if c["lograda"] else ": se escapó"), b)
        if s["reglas"]:
            self.title("Reglas")
            for r in s["reglas"]:
                if r["activa"]:
                    self.add(label("•  " + r["texto"], wrap=True))

    def _route(self, done: bool):
        text = self.route.text().strip()
        if not text:
            self.keyboard.emit(self.route)
            return
        self.route.clear()
        self.run.apply({"tipo": "captura", "ruta": text, "lograda": done})


class PcSheet(Sheet):
    """Los que están en las cajas."""

    def __init__(self, run: Run):
        super().__init__("En el PC")
        self.run = run
        self.build()

    def refresh(self, _event):
        self.fresh()
        self.build()

    def build(self):
        s = self.run.s
        if not s["reserva"]:
            self.note("Aquí salen los Pokémon que captures con el equipo lleno y los que mandes al PC.")
        for m in s["reserva"]:
            b = button("Al equipo")
            b.setEnabled(len(s["equipo"]) < TEAM_MAX)
            b.clicked.connect(lambda _=False, mid=m["id"]: self.run.apply(
                {"tipo": "entra", "de_reserva": mid}))
            self.line(f"{name_of(m)}, nivel {m['nivel']['valor']}", b)


class OtherGameSheet(Sheet):
    """La partida del juego no es la de este intento."""
    order = Signal(str, object)

    def __init__(self, waiting: bool):
        super().__init__("Otra partida")
        if waiting:
            self.note("Este intento está vacío y la partida del juego sigue siendo la del anterior. "
                      "Empieza una nueva en el juego y guarda: el panel se rellenará solo.")
        else:
            self.note("La partida que has abierto es de otro entrenador. El panel no ha tocado nada.")
            self.action("Empezar otro intento", lambda: self.order.emit("retry", None), "refresh",
                        "primary", "Lo de ahora se guarda: lo tienes en Opciones")
        self.action("Seguir con esta partida" if waiting else "Es el mismo locke",
                    lambda: self.order.emit("same", None),
                    tip="El panel se pone al día con la partida que hay en el juego")


class MenuSheet(Sheet):
    order = Signal(str, object)

    def __init__(self, run: Run, prefs: dict, runs: list):
        super().__init__("Opciones")
        order = self.order.emit
        self.title("Panel")
        side = self.add(Choice([("left", "Izquierda"), ("right", "Derecha")], prefs["side"]))
        side.chosen.connect(lambda v: order("side", v))
        self.note("Ancho")
        width = self.add(Choice([(320, "Estrecho"), (None, "Automático"), (480, "Ancho")],
                                prefs["width"]))
        width.chosen.connect(lambda v: order("width", v))
        self.action("Diseño del panel…", lambda: order("designs", None),
                    tip="Cambia el fondo por el de un juego que hayas completado")
        sw = ToggleSwitch()
        sw.setChecked(prefs["immersive"])
        sw.toggled.connect(lambda on: order("immersive", on))
        self.line("Modo inmersivo", sw, "Tapa el escritorio con un fondo de V Project")
        toggles = {}
        for text, key, tip in (("Animaciones", "anim", "Estrellas, la bola de captura y lo demás"),
                               ("Fondo animado", "live", "El fondo del diseño y las llamas de las vidas. "
                                "Sin «Animaciones», también se para"),
                               ("Sonidos", "sound", "Bajitos, uno para cada cosa que pasa")):
            sw = ToggleSwitch()
            sw.setChecked(prefs[key])
            toggles[key] = sw
            sw.toggled.connect(lambda on, k=key: order(k, on))
            self.line(text, sw, tip)
        volume = QSlider(Qt.Horizontal)
        volume.setRange(0, 100)
        volume.setSingleStep(5)
        volume.setPageStep(10)
        volume.setFixedWidth(120)
        volume.setValue(sonidos.level(prefs["volume"]))
        volume.setEnabled(prefs["sound"])
        # Al soltarlo, no mientras se arrastra: suena una vez, para oír cómo queda, y se guarda
        volume.sliderReleased.connect(lambda: order("volume", volume.value()))
        volume.valueChanged.connect(lambda v: volume.isSliderDown() or order("volume", v))
        toggles["sound"].toggled.connect(volume.setEnabled)
        self.line("Volumen", volume, "Solo el de los sonidos del panel. El del juego no cambia")
        self.volume = volume
        toggles["live"].setEnabled(prefs["anim"])
        toggles["anim"].toggled.connect(toggles["live"].setEnabled)
        self.action(f"Ocultar ({HIDE_KEYS})", lambda: order("hide", None),
                    tip="Con las mismas teclas vuelve a salir")
        self.title("Locke")
        if watcher.supported(run.s["juego"]["clave"]):
            sw = ToggleSwitch()
            sw.setChecked(prefs["auto"])
            sw.toggled.connect(lambda on: order("auto", on))
            self.line("Rellenar solo", sw, "Lee el juego y la partida, sin tocarlos. Lo que "
                      "corrijas a mano manda")
        sw = ToggleSwitch()
        sw.setChecked(run.s["confirmar_solo"])
        sw.toggled.connect(lambda on: run.edit(lambda s: s.update(confirmar_solo=on)))
        self.line("Dar por caído sin preguntar", sw,
                  "Cuando el panel vea que se ha debilitado. Si no, te lo pregunta")
        if any(f.get("fijado") for f in run.facts()):
            self.action("Volver a lo automático", lambda: run.apply({"tipo": "soltar"}),
                        tip="Suelta todo lo que has corregido a mano")
        self.action("Configurar el locke…", lambda: order("setup", None),
                    tip="Vidas, reglas y gimnasios, en la ventana de PokeLauncher")
        self.again = self.action("Nuevo intento", self._again, "refresh")
        self._sure = False
        if len(runs) > 1:
            self.title("Otras partidas de locke")
            for path, s in runs:
                if s["id"] == run.s["id"]:
                    continue
                self.action(run_label(s), lambda p=path: order("run", p))

    def _again(self):
        if self._sure:
            self.order.emit("retry", None)
            return
        self._sure = True
        self.again.setText("Pulsa otra vez: equipo y medallas a cero")


class DesignSheet(Sheet):
    """Elegir el fondo del panel entre los desbloqueados."""
    chosen = Signal(str)

    def __init__(self, design: str):
        super().__init__("Diseño del panel")
        self.design = design
        self.buttons: dict[str, QPushButton] = {}
        panel_designs.DesignCache.get().loaded.connect(self._picture)
        self.build()

    def build(self):
        self.fresh()
        self.buttons.clear()
        have = designs.unlocked()
        for x in ("", *have):
            b = self.action(designs.title(x), lambda x=x: self._pick(x))
            b.setCheckable(True)
            b.setChecked(x == self.design)
            b.setStyleSheet("text-align: left;" + (f"border: 2px solid {theme.LIVE};" if x == self.design else ""))
            b.setIconSize(QSize(64, 36))
            b.setIcon(QIcon(panel_designs.thumb(x, 64, 36)))
            self.buttons[x] = b
        self.body.addSpacing(6)
        self.note("Completa un juego para desbloquear su diseño. Si acabas con un variocolor en el "
                  "equipo, el shiny." + ("" if have else " De momento no tienes ninguno."))

    def _pick(self, design: str):
        self.design = design
        self.chosen.emit(design)
        self.build()

    def _picture(self, design: str):
        if design in self.buttons:
            self.buttons[design].setIcon(QIcon(panel_designs.thumb(design, 64, 36)))


def run_label(s: dict) -> str:
    end = ", terminado" if s["terminado"] else ""
    return (f"{s['nombre'] or KINDS[s['tipo']]}, intento {s['contadores']['intentos']['valor']}"
            f"{end} ({_date(s['cambiado'])})")


def _date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y")
    except ValueError:
        return ""


class PanelView(QWidget):
    """El tablero y, encima, la hoja que esté abierta."""
    keyboard = Signal(bool, bool)          # (pedirlo o devolverlo, si hay que dárselo al juego)
    order = Signal(str, object)            # side, width, strip, hide, immersive, anim, live, sound, design, run,
                                           # retry, setup, export

    def __init__(self, run: Run, prefs: dict, list_runs=lambda: []):
        super().__init__()
        self.prefs, self.list_runs = prefs, list_runs
        self.board = Board(run, prefs["side"], self)
        self.board.strip = prefs["strip"]
        self.board.animate, self.board.live = prefs["anim"], prefs["live"]
        self.board.set_design(designs.usable(prefs.get("design", "")))
        self.board.play = self._sound
        self.board.asked.connect(self._asked)
        self.sheet: Sheet | None = None
        self.typing = False
        self._run = None
        self.set_run(run)

    @property
    def run(self) -> Run:
        return self._run

    def set_run(self, run: Run):
        if self._run is not None:
            self._run.listeners.remove(self._event)
            self.board.set_run(run)
        self._run = run
        run.listeners.append(self._event)
        self.close_sheet()

    def detach(self):
        self.board.detach()
        if self._event in self._run.listeners:
            self._run.listeners.remove(self._event)

    def _event(self, event: dict):
        if self.sheet:
            self.sheet.refresh(event)

    def _sound(self, kind: str):
        if self.prefs["sound"]:
            sonidos.play(kind, self.prefs["volume"])

    def _asked(self, what: str, who: str):
        run = self._run
        if what == "plegar":
            self.set_strip(not self.board.strip)
            self.order.emit("strip", self.board.strip)
        elif what == "reintentar":
            self.order.emit("retry", None)
        elif what == "menu":
            sheet = MenuSheet(run, self.prefs, self.list_runs())
            sheet.order.connect(self._order)
            self.open_sheet(sheet)
        elif what == "otra":
            sheet = OtherGameSheet(self.board.reading == "espera")
            sheet.order.connect(self._order)
            self.open_sheet(sheet)
        elif what == "exportar":
            self.close_sheet()                       # lo que diga sale en el tablero
            self.order.emit("export", None)
        elif what == "mas":
            sheet = MoreSheet(run)
            sheet.export.connect(lambda: self._asked("exportar", ""))
            self.open_sheet(sheet)
        elif what == "pc":
            self.open_sheet(PcSheet(run))
        elif what == "anadir":
            sheet = AddSheet(run)
            self.open_sheet(sheet)
            self._keyboard(sheet.species.edit)       # a esto se viene a escribir
        elif what == "pokemon" and run.mon(who):
            self.open_sheet(MonSheet(run, who))
        elif what == "tumba":
            self.open_sheet(GraveSheet(run, who))

    def _order(self, what: str, value):
        if what == "designs":
            sheet = DesignSheet(self.board.design)
            sheet.chosen.connect(lambda x: self._order("design", x))
            self.open_sheet(sheet)
            return
        if what == "design":
            self.board.set_design(value)
        if what in ("hide", "run", "retry", "setup"):
            self.close_sheet()
        elif what == "anim":
            self.board.animate = value
            self.board.update()
        elif what == "live":
            self.board.live = value
            self.board.update()
        elif what in ("sound", "volume"):
            self.prefs[what] = value
            if value:
                self._sound("nivel")                # para que oigas cómo suenan
        self.order.emit(what, value)

    def set_strip(self, on: bool):
        self.close_sheet()
        self.board.strip = on
        self.board.update()

    # --- hojas
    def open_sheet(self, sheet: Sheet):
        self.close_sheet()
        self.sheet = sheet
        sheet.setParent(self)
        sheet.closed.connect(self.close_sheet)
        sheet.keyboard.connect(self._keyboard)
        self.resizeEvent(None)
        self.board.covered = True                    # la hoja lo tapa: que no se mueva para nadie
        sheet.show()
        sheet.raise_()

    def close_sheet(self):
        sheet, self.sheet = self.sheet, None
        if sheet:
            sheet.hide()
            sheet.deleteLater()
            self.board.covered = False
            self.board.update()
        self._keyboard(None)

    def _keyboard(self, field: Field | None):
        if field is None:
            if self.typing:
                self.typing = False
                self.keyboard.emit(False, True)
            return
        self.typing = True
        self.keyboard.emit(True, True)
        field.setFocus(Qt.MouseFocusReason)

    def lost_window(self):
        """Has pulsado en otra ventana mientras escribías: ya tiene ella el teclado."""
        if self.typing:
            self.typing = False
            self.keyboard.emit(False, False)

    def event(self, e):
        if e.type() == QEvent.WindowDeactivate:
            QTimer.singleShot(0, self.lost_window)
        return super().event(e)

    def resizeEvent(self, _):
        self.board.setGeometry(self.rect())
        if self.sheet:
            top = 48 if self.height() < LOW else 58
            self.sheet.setGeometry(0, top, self.width(), self.height() - top)
