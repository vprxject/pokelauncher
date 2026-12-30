"""Ventanas de las opciones de una ROM randomizada: verlas, y qué va a cambiar antes de aplicar una edición."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import rando_edit
from ..romscan import Game
from . import theme
from .widgets import Callout, button, cover_pixmap, label


def _scroll(*widgets: QWidget) -> QScrollArea:
    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 4, 16, 8)
    col.setSpacing(12)
    for w in widgets:
        col.addWidget(w)
    col.addStretch(1)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(body)
    return scroll


def _text(content: str) -> QLabel:
    lab = label(content, wrap=True, rich=True)
    lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lab


def _head(game: Game, title: str) -> QHBoxLayout:
    head = QHBoxLayout()
    head.setSpacing(16)
    cover = QLabel()
    cover.setPixmap(cover_pixmap(game, 72, 72))
    head.addWidget(cover, 0, Qt.AlignTop)
    txt = QVBoxLayout()
    txt.setSpacing(4)
    txt.addWidget(label(title, "h1", wrap=True))
    seed = label(f"{game.shown}, semilla {game.rando.get('seed', '?')}", "muted", wrap=True)
    seed.setTextInteractionFlags(Qt.TextSelectableByMouse)
    txt.addWidget(seed)
    txt.addStretch(1)
    head.addLayout(txt, 1)
    return head


def ask_name(parent, name: str) -> str | None:
    """Pide el nombre de una randomizada. None si cancela; vacío, sin nombre."""
    text, ok = QInputDialog.getText(parent, "Nombre de la ROM randomizada",
                                    "Ponle un nombre para distinguirla en Randomizadas. Lo puedes cambiar cuando quieras.",
                                    QLineEdit.Normal, name)
    return " ".join(re.sub(r"[<>]", "", text).split())[:60].strip() if ok else None


class RandoOptionsDialog(QDialog):
    """`accept` = editar. `why_not`: por qué no se puede editar, o ""."""

    def __init__(self, game: Game, base: Game | None, why_not: str = "", parent=None):
        super().__init__(parent)
        values, string = rando_edit.saved_values(game.rando), game.rando.get("settings_string") or ""
        self.setWindowTitle("Opciones del randomizado")
        theme.dark_title_bar(self)
        self.setMinimumSize(560, 460)
        self.resize(640, 660)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        lay.addLayout(_head(game, "Opciones de esta ROM"))

        groups = rando_edit.describe(values, base or game) if values else []
        if groups:
            text = self._table(groups)
        elif values:
            text = "No cambia nada del juego original."
        elif string:
            text = ("La creaste pegando una cadena de ajustes. El launcher no puede leer qué opciones lleva, pero sí "
                    "puedes cambiar esa cadena por otra.")
        else:
            text = "No se han guardado sus opciones: falta el archivo «.rando.json» que va al lado de la ROM."
        self.table = _text(text)
        lay.addWidget(_scroll(self.table), 1)

        strange = len(rando_edit.unknown_options(values))
        if strange:
            lay.addWidget(Callout("warn", "Lleva 1 opción que esta versión del launcher no conoce: no sale aquí, y se "
                                          "perdería al editar." if strange == 1 else
                                          f"Lleva {strange} opciones que esta versión del launcher no conoce: no "
                                          "salen aquí, y se perderían al editar."))
        if why_not:
            lay.addWidget(Callout("info", html.escape(why_not)))

        row = QHBoxLayout()
        row.setSpacing(8)
        copy = button("Copiar cadena de ajustes", "copy")
        copy.setVisible(bool(string))
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(string), copy.setText("Copiada")))
        close = button("Cerrar")
        close.clicked.connect(self.reject)
        self.edit_btn = button("Editar", "sparkle", "primary")
        self.edit_btn.setEnabled(not why_not)
        self.edit_btn.clicked.connect(self.accept)
        row.addWidget(copy)
        row.addStretch(1)
        row.addWidget(close)
        row.addWidget(self.edit_btn)
        lay.addLayout(row)

    @staticmethod
    def _table(groups) -> str:
        out = ""
        for group, rows in groups:
            out += (f"<tr><td colspan='2' style='padding:14px 0 4px 0; font-size:16px; font-weight:600'>"
                    f"{html.escape(group)}</td></tr>")
            for name, value, child in rows:
                out += (f"<tr><td width='58%' style='color:{theme.MUTED}; padding:3px 16px 3px "
                        f"{18 if child else 0}px'>{html.escape(name)}</td>"
                        f"<td style='padding:3px 0'>{html.escape(value)}</td></tr>")
        return f"<table width='100%' cellspacing='0' cellpadding='0'>{out}</table>"


class ApplyDialog(QDialog):
    """Lo que cambia entre la ROM de ahora y la editada, ya creada y comparada. `accept` = aplicar.

    `changed`: opciones tocadas, de rando_edit.option_changes (None si va con cadena de ajustes).
    `parts`: {parte: cuántos}, o None si no se han podido comparar."""

    def __init__(self, game: Game, changed: list | None, parts: dict[str, int] | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Editar la ROM randomizada")
        theme.dark_title_bar(self)
        self.setMinimumSize(560, 480)
        self.resize(660, 700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        lay.addLayout(_head(game, "¿Aplicar los cambios?"))

        keys = {o.key for o, _a, _b in changed or []}
        team = [k for k in rando_edit.TEAM if k in (parts or {})]
        world = [k for k in rando_edit.WORLD if k in (parts or {})]
        blocks: list[QWidget] = []
        if parts is None:
            self.safe = False
            blocks.append(Callout("warn", "<b>No he podido comparar las dos ROMs.</b> No sé si cambia algo de los Pokémon "
                                          "que ya tienes. Lo más seguro es no aplicarlo."))
        elif not team:
            self.safe = True
            blocks.append(Callout("ok", "<b>Tus Pokémon se quedan como están</b>: mismos tipos, estadísticas, "
                                        "habilidades, evoluciones y movimientos."))
        else:
            self.safe = False
            text = ("<b>Esto cambia también en los Pokémon que ya tienes:</b><ul style='margin:4px 0 0 -22px'>"
                    + "".join(f"<li>{rando_edit.TEAM[k]}"
                              + (" (no lo he podido comprobar)" if parts[k] < 0 else "") + "</li>" for k in team)
                    + "</ul>")
            if team == ["palettes"] and "PokemonPalettesMod" not in keys:
                text += ("<br>Es solo el aspecto. A veces los colores al azar no se repiten. Si prefieres los de ahora, no lo "
                         "apliques y vuelve a intentarlo.")
            elif changed is not None and not keys & rando_edit.TEAM_OPTIONS:
                text += ("<br>No lo has tocado tú, pero esta vez no he podido dejarlo igual. "
                         "Lo más seguro es no aplicarlo.")
            else:
                text += "<br>Siguen siendo los mismos Pokémon, con su nivel y los movimientos que ya saben."
            blocks.append(Callout("warn", text))
        if changed:
            rows = "".join(f"<tr><td width='46%' style='color:{theme.MUTED}; padding:3px 14px 3px 0'>{html.escape(o.label)}"
                           f"</td><td width='27%' style='color:{theme.MUTED}; padding:3px 14px 3px 0'>{html.escape(a)}</td>"
                           f"<td style='padding:3px 0'>{html.escape(b)}</td></tr>" for o, a, b in changed)
            head = "".join(f"<td style='color:{theme.FAINT}; padding:3px 14px 3px 0'>{t}</td>"
                           for t in ("", "Antes", "Ahora"))
            blocks.append(_text("<b>Opciones que has cambiado</b>"
                                f"<table width='100%' cellspacing='0' cellpadding='0'><tr>{head}</tr>{rows}</table>"))
        if world:
            blocks.append(_text("<b>Cambia en el resto del juego</b><br>"
                                + "<br>".join(rando_edit.WORLD[k] + (" (no lo he podido comprobar)" if parts[k] < 0 else "")
                                              for k in world)
                                + f"<br><span style='color:{theme.MUTED}'>Puede haber cosas que no has tocado: al cambiar "
                                  "una opción se vuelve a sortear su parte entera, y lo que depende de ella.</span>"))
        notes = []
        if "BattleStyleMode" in keys:
            notes.append("En los combates dobles, triples o rotatorios lleva Pokémon suficientes: con menos, el juego puede "
                         "bloquearse.")
        if keys & rando_edit.ONLY_NEW_GAME:
            notes.append("Los iniciales y lo que pasa al empezar no cambian en una partida empezada.")
        if game.platform in ("3ds", "switch"):
            notes.append("El juego original y sus otras versiones random usan esta misma partida.")
        notes.append("<b>No cargues estados guardados del emulador hechos antes de editar.</b> Entra con la partida que "
                     "guardaste dentro del juego.")
        size = game.rom_path.stat().st_size / 1024 ** 2 if game.rom_path.exists() else 0
        notes.append("Antes de aplicar se copian tu partida y la ROM de ahora"
                     + (f" ({size / 1024:.1f} GB)" if size >= 1000 else f" ({size:.0f} MB)" if size >= 1 else "")
                     + ". Para volver a ella: botón ⋯ › «Volver a la ROM de antes de editar».")
        blocks.append(_text("<b>Ten en cuenta</b><br>" + "<br>".join(notes)))
        lay.addWidget(_scroll(*blocks), 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.no_btn = button("No cambiar nada")
        self.no_btn.clicked.connect(self.reject)
        self.yes_btn = button("Aplicar a esta ROM", "check", "primary")
        self.yes_btn.clicked.connect(self.accept)
        for b in (self.no_btn, self.yes_btn):
            b.setAutoDefault(True)
        (self.yes_btn if self.safe else self.no_btn).setDefault(True)
        row.addStretch(1)
        row.addWidget(self.no_btn)
        row.addWidget(self.yes_btn)
        lay.addLayout(row)
