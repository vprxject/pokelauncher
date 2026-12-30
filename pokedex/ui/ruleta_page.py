"""Pestaña «Ruleta»: dos ruletas (ganador y perdedor) para los lockes.

- WheelWidget pinta la rueda (casillas intercaladas según el porcentaje), la anima y
  avisa de la opción que ha salido. La opción se decide antes de girar con los
  porcentajes exactos; la animación solo «aterriza» en una de sus casillas.
- RoulettePage junta las dos ruletas, el botón de girar las dos y el historial.
- OptionsDialog edita las opciones: porcentajes, nombres, añadir (con Ditto) y quitar.
"""
from __future__ import annotations

import math
import random
from datetime import datetime

from PySide6.QtCore import (QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation,
                            Signal)
from PySide6.QtGui import (QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRegion)
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import pkhex, ruleta, ruleta_sonido
from ..config import Config
from ..panel import store as panel_store
from ..romscan import Game
from . import icons, theme
from .pkhex_dialogs import (ROLE_CHECK, ROLE_DEX, ROLE_SHINY, ROLE_SUB, ApplyDialog,
                            SpriteRowDelegate, confirm_penalty, run_async)
from .sprites import SpriteCache, sprite_or_placeholder
from .widgets import Combo, LinkButton, button, card, chip, divider, icon_button, label, slab


def hidpi(pix: QPixmap, size: int) -> QPixmap:
    """Escala un sprite a `size` px lógicos con buena nitidez en pantallas con escalado."""
    out = pix.scaled(QSize(size * 2, size * 2), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out.setDevicePixelRatio(2.0)
    return out


def slot_color(i: int) -> QColor:
    if i < len(theme.SLOTS):
        return QColor(theme.SLOTS[i])
    return QColor.fromHsvF(((i * 0.618034) % 1.0), 0.58, 0.72)


# --- la rueda ---------------------------------------------------------------------------------
class WheelWidget(QWidget):
    spun = Signal(int)            # índice (en options) de la opción que ha salido
    hub_clicked = Signal()

    def __init__(self, parent=None, interactive: bool = True):
        super().__init__(parent)
        self.options: list[ruleta.Option] = []
        self.slots: list[int] = []
        self.rotation = 0.0           # grados, sentido horario
        self.highlight: int | None = None
        self.interactive = interactive
        self._cache: QPixmap | None = None
        self._cache_key = None
        self._target: int | None = None
        self._from = self._to = 0.0
        self.anim = QVariantAnimation(self)      # el tiempo, de 0 a 1; el frenado, en ruleta.py
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.valueChanged.connect(self._on_anim)
        self.anim.finished.connect(self._on_done)
        self.pop = 0.0                  # 0…1: la casilla ganadora se separa de la rueda
        self.pop_anim = QVariantAnimation(self)
        self.pop_anim.setDuration(520)
        self.pop_anim.setStartValue(0.0)
        self.pop_anim.setEndValue(1.0)
        self.pop_anim.setEasingCurve(QEasingCurve.OutBack)
        self.pop_anim.valueChanged.connect(self._on_pop)
        self.setMinimumSize(240, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        if interactive:
            self.setCursor(Qt.PointingHandCursor)
        SpriteCache.get().loaded.connect(lambda _k: self.invalidate())

    # datos
    def set_options(self, options: list[ruleta.Option]):
        self.options = list(options)
        self.slots = ruleta.build_slots(self.options)
        self.highlight = None
        self.invalidate()

    def invalidate(self):
        self._cache = None
        self.update()

    def spinning(self) -> bool:
        return self.anim.state() == QVariantAnimation.Running

    def heightForWidth(self, w):
        return w

    def hasHeightForWidth(self):
        return True

    # tirada
    def spin(self, duration: int | None = None) -> int | None:
        if self.spinning() or not self.slots:
            return None
        rng = random.SystemRandom()
        target = ruleta.pick(self.options, rng)
        positions = [k for k, i in enumerate(self.slots) if i == target]
        k = rng.choice(positions)
        n = len(self.slots)
        w = 360.0 / n
        # la casilla k (centrada en k·w) tiene que acabar arriba: rotación ≡ −k·w (mod 360)
        jitter = rng.uniform(-0.36, 0.36) * w
        final_mod = (-(k * w) + jitter) % 360
        start = self.rotation
        delta = (final_mod - start % 360) % 360
        self._from, self._to = start, start + delta + 360 * rng.randint(3, 4)
        self._target = target
        self.highlight = None
        self.anim.stop()
        self.anim.setDuration(duration or rng.randint(9000, 10000))
        self.anim.start()
        return target

    def crossings(self) -> list[float]:
        """Segundos, desde el inicio de la tirada, en que cada casilla pasa bajo el puntero."""
        secs = self.anim.duration() / 1000
        return [t * secs for t in ruleta.crossings(self._from, self._to, len(self.slots))]

    def _on_pop(self, v):
        self.pop = float(v)
        self.update()

    def _on_anim(self, v):
        self.rotation = self._from + (self._to - self._from) * ruleta.spin_progress(float(v))
        self.update()

    def _on_done(self):
        self.rotation %= 360
        n = len(self.slots)
        if n and self._target is not None:
            w = 360.0 / n
            k = round(((-self.rotation) % 360) / w) % n
            self.highlight = k
            self.pop = 0.0
            self.pop_anim.start()
            self.spun.emit(self._target)
        self._target = None

    def mousePressEvent(self, e):
        if not self.interactive:
            return
        c = QPointF(self.width() / 2, self.height() / 2)
        r = self._radius() * 0.2
        if (QPointF(e.position()) - c).manhattanLength() < r * 1.4:
            self.hub_clicked.emit()

    # pintado
    def _radius(self) -> float:
        return min(self.width(), self.height()) / 2 - 20

    def _render_wheel(self, R: float) -> QPixmap:
        ratio = self.devicePixelRatioF()
        size = int((2 * R + 4) * ratio)
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        pix.setDevicePixelRatio(ratio)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.translate(R + 2, R + 2)
        n = len(self.slots)
        if not n:
            p.setPen(QPen(QColor(theme.BORDER_STRONG), 2, Qt.DashLine))
            p.setBrush(QColor(theme.SURFACE))
            p.drawEllipse(QPointF(0, 0), R, R)
            p.end()
            return pix
        w = 360.0 / n
        rect = QRectF(-R, -R, 2 * R, 2 * R)
        arc_at = lambda r: 2 * math.pi * r * w / 360      # ancho de una casilla a radio r
        rim = max(7.0, R * 0.045)                         # canto con el color de cada opción
        sprite_r = R * 0.81
        sprite_size = max(12.0, min(R * 0.24, arc_at(sprite_r) * 1.1))
        text_r0, text_r1 = R * 0.24, sprite_r - sprite_size / 2 - 4
        show_text = arc_at(R * 0.45) >= 13 and (text_r1 - text_r0) > 40
        font = theme.text_font(int(max(9, min(14, arc_at(R * 0.42) * 0.62))), 600)
        fm = QFontMetrics(font)

        for k, oi in enumerate(self.slots):
            opt = self.options[oi]
            p.save()
            p.rotate(k * w)
            path = QPainterPath(QPointF(0, 0))
            path.arcTo(rect, 90 + w / 2, -w)
            path.closeSubpath()
            line = QPen(QColor(theme.BG), 1.6)
            p.setPen(line)
            p.setBrush(slot_color(oi))
            p.drawPath(path)
            inner = QPainterPath(QPointF(0, 0))
            inner.arcTo(rect.adjusted(rim, rim, -rim, -rim), 90 + w / 2, -w)
            inner.closeSubpath()
            tone = (theme.SURFACE_2, theme.SURFACE_3)[k % 2]
            if k == n - 1 and n % 2:                      # impares: la última no repite tono
                tone = theme.SURFACE
            p.setBrush(QColor(tone))
            p.drawPath(inner)
            # sprite (mirando hacia fuera)
            spr = sprite_or_placeholder(opt.pokemon, opt.shiny, opt.pokemon_name or opt.name, 96)
            s = sprite_size
            p.drawPixmap(QRectF(-s / 2, -sprite_r - s / 2, s, s), spr, QRectF(spr.rect()))
            # texto en sentido radial, del centro hacia fuera
            if show_text:
                p.rotate(-90)
                p.setFont(font)
                p.setPen(QColor(theme.TEXT))
                length = text_r1 - text_r0
                txt = fm.elidedText(opt.name, Qt.ElideRight, int(length))
                p.drawText(QRectF(text_r0, -fm.height() / 2, length, fm.height()),
                           Qt.AlignVCenter | Qt.AlignLeft, txt)
            p.restore()

        p.end()
        return pix

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        R = self._radius()
        if R < 20:
            return
        c = QPointF(self.width() / 2, self.height() / 2 + 6)
        key = (round(R), len(self.slots), self.devicePixelRatioF())
        if self._cache is None or self._cache_key != key:
            self._cache = self._render_wheel(R)
            self._cache_key = key
        spinning = self.spinning()
        n = len(self.slots)

        # Girando está «encendida»: un aro dorado la rodea
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.LIVE if spinning else theme.SURFACE_3), 3))
        p.drawEllipse(c, R + 7, R + 7)

        disc = QRectF(-R - 2, -R - 2, 2 * R + 4, 2 * R + 4)
        p.save()
        p.translate(c)
        p.rotate(self.rotation)
        p.drawPixmap(disc, self._cache, QRectF(self._cache.rect()))
        if n and self.highlight is not None and not spinning:
            # Resultado: lo demás se apaga y la casilla que ha salido se adelanta
            w = 360.0 / n
            slice_ = QPainterPath(QPointF(0, 0))
            slice_.arcTo(QRectF(-R, -R, 2 * R, 2 * R), 90 + w / 2, -w)
            slice_.closeSubpath()
            veil = QColor(theme.BG)
            veil.setAlphaF(0.72 * min(1.0, max(0.0, self.pop)))
            p.setPen(Qt.NoPen)
            p.setBrush(veil)
            p.drawEllipse(QPointF(0, 0), R + 1, R + 1)
            p.rotate(self.highlight * w)
            grow = 1 + 0.05 * self.pop
            p.scale(grow, grow)
            p.save()
            p.setClipPath(slice_)
            p.rotate(-self.highlight * w)
            p.drawPixmap(disc, self._cache, QRectF(self._cache.rect()))
            p.restore()
            p.setPen(QPen(QColor(theme.ACCENT), 3.5, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(slice_)
        p.restore()

        # Centro: la llama, encendida mientras gira
        hub = R * 0.2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.BG))
        p.drawEllipse(c, hub + 3, hub + 3)
        p.setBrush(QColor(theme.SURFACE_3 if self.interactive and self.underMouse()
                          and not spinning else theme.SINK))
        p.drawEllipse(c, hub, hub)
        k = hub * 1.15 / 70
        p.save()
        p.translate(c)
        p.scale(k, k)
        p.translate(-128, -95)
        p.setBrush(QColor(theme.LIVE) if spinning else Qt.NoBrush)
        p.setPen(QPen(QColor(theme.LIVE if spinning else theme.MUTED), 2 / k))
        p.drawPath(icons.flame_path())
        p.restore()

        # Puntero, con «tic» al pasar por cada casilla
        wobble = 0.0
        if n and spinning:
            w = 360.0 / n
            frac = (((-self.rotation) % 360) / w + 0.5) % 1.0     # 0 = justo en un borde
            if frac < 0.3:
                wobble = -16 * (1 - frac / 0.3)
        p.save()
        p.translate(c.x(), c.y() - R - 6)
        p.rotate(wobble)
        k = min(1.0, max(0.7, R / 210))
        p.scale(k, k)
        half = 32 * theme.CUT                                     # la punta, a 20° por lado
        p.setPen(QPen(QColor(theme.BG), 4, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
        p.setBrush(QColor(theme.ACCENT))
        p.drawPolygon(QPolygonF([QPointF(-half - 2, -12), QPointF(half + 2, -12),
                                 QPointF(3, 22), QPointF(-3, 22)]))
        p.restore()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


# --- tarjeta de una ruleta -----------------------------------------------------------------------
class RouletteCard(QFrame):
    result = Signal(str, object)          # rueda, opción
    apply_requested = Signal(object)      # la propia tarjeta
    started = Signal(object, object)      # la propia tarjeta, la opción que va a salir

    def __init__(self, config: Config, wheel: str, parent=None):
        super().__init__(parent)
        self.config = config
        self.wheel_name = wheel
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.addWidget(label(ruleta.WHEEL_TITLES[wheel], "h1"), 1)
        self.edit_btn = LinkButton("Opciones", "Cambiar porcentajes y opciones")
        self.edit_btn.clicked.connect(self.edit)
        head.addWidget(self.edit_btn, 0, Qt.AlignVCenter)
        lay.addLayout(head)

        self.wheel = WheelWidget()
        self.wheel.spun.connect(self._on_spun)
        self.wheel.hub_clicked.connect(self.spin)
        lay.addWidget(self.wheel, 1)

        res = card()
        rl = QHBoxLayout(res)
        rl.setContentsMargins(14, 10, 14, 10)
        rl.setSpacing(12)
        self.res_sprite = QLabel()
        self.res_sprite.setFixedSize(52, 52)
        self.res_sprite.setAlignment(Qt.AlignCenter)
        rt = QVBoxLayout()
        rt.setSpacing(2)
        self.res_title = label("", "h3")
        self.res_desc = label("", "caption", wrap=True)
        rt.addStretch(1)
        rt.addWidget(self.res_title)
        rt.addWidget(self.res_desc)
        rt.addStretch(1)
        rl.addWidget(self.res_sprite)
        rl.addLayout(rt, 1)
        self.apply_btn = button("Aplicar", None, "primary",
                                tip="Aplicarlo a tu partida (se hace una copia antes)")
        self.apply_btn.clicked.connect(lambda: self.apply_requested.emit(self))
        self.apply_btn.hide()
        self.rule_chip = chip("Solo regla")
        self.rule_chip.setToolTip("Esta opción no cambia nada en la partida: la cumplís vosotros.")
        self.rule_chip.hide()
        self.done_chip = chip("Aplicado", "ok")
        self.done_chip.hide()
        rl.addWidget(self.apply_btn, 0, Qt.AlignVCenter)
        rl.addWidget(self.rule_chip, 0, Qt.AlignVCenter)
        rl.addWidget(self.done_chip, 0, Qt.AlignVCenter)
        res.setFixedHeight(76)
        lay.addWidget(res)

        # Lo coloca la pestaña, junto a «Girar las dos», que es la acción principal
        self.spin_btn = button(f"Girar {wheel}", "wheel", "primary", "lg")
        self.spin_btn.set_quiet(True)
        self.spin_btn.clicked.connect(self.spin)
        self.current: ruleta.Option | None = None
        self.entry_id = ""               # id de la tirada en el historial
        self.applied = ""                # mensaje si ya se aplicó a la partida
        self.busy = False
        SpriteCache.get().loaded.connect(lambda _k: self._show_result())
        self.reload()

    def reload(self):
        self.options = ruleta.load(self.config, self.wheel_name)
        self.wheel.set_options(self.options)
        self.current = None
        self._show_result()
        self.spin_btn.setEnabled(bool(ruleta.active(self.options)))

    def spin(self, duration: int | None = None):
        if self.busy:
            return
        target = self.wheel.spin(duration)
        if target is not None:
            self.spin_btn.setEnabled(False)
            self.edit_btn.setEnabled(False)
            self.current = None
            self.applied = ""
            self.res_sprite.setPixmap(icons.pixmap("wheel", theme.LIVE, 30))
            self.res_title.setText("Girando…")
            self.res_desc.setText("")
            self._update_actions()
            self.started.emit(self, self.options[target])

    def _on_spun(self, idx: int):
        self.current = self.options[idx]
        self.applied = ""
        self._show_result()
        self.spin_btn.setEnabled(True)
        self.edit_btn.setEnabled(True)
        self.entry_id = ruleta.add_history(self.config, self.wheel_name, self.current)
        self.result.emit(self.wheel_name, self.current)

    def set_busy(self, busy: bool):
        self.busy = busy
        self.apply_btn.setEnabled(not busy)
        self.apply_btn.setText("Aplicando…" if busy else "Aplicar")
        self.spin_btn.setEnabled(not busy and bool(ruleta.active(self.options)))

    def mark_applied(self, message: str):
        self.applied = message
        self.res_desc.setText(message)
        self._update_actions()

    def _update_actions(self):
        o = self.current
        spinning = self.wheel.spinning()
        has_action = bool(o) and bool(pkhex.action_for(o))
        self.apply_btn.setVisible(bool(o) and has_action and not self.applied and not spinning)
        self.done_chip.setVisible(bool(o) and bool(self.applied) and not spinning)
        self.rule_chip.setVisible(bool(o) and not has_action and not spinning)

    def _show_result(self):
        o = self.current
        if self.wheel.spinning():
            return
        if not o:
            self._update_actions()
            n = len(ruleta.active(self.options))
            self.res_sprite.setPixmap(icons.pixmap("wheel", theme.FAINT, 30))
            self.res_title.setText("Sin tirar todavía" if n else "Sin opciones activas")
            self.res_desc.setText(f"{n} opciones en la ruleta" if n else
                                  "Pon algún porcentaje en Opciones.")
            return
        pix = sprite_or_placeholder(o.pokemon, o.shiny, o.pokemon_name or o.name, 96)
        self.res_sprite.setPixmap(hidpi(pix, 52))
        self.res_title.setText(o.name)
        self.res_desc.setText(self.applied or o.desc or ("Opción personalizada" if o.custom else ""))
        self._update_actions()

    def edit(self):
        dlg = OptionsDialog(self.config, self.wheel_name, self)
        if dlg.exec():
            self.reload()


class ActionStrip(QWidget):
    """Botones seguidos con los cortes en paralelo, separados por una rendija."""
    H, GAP = 54, 6

    def __init__(self, buttons: list[QWidget], parent=None):
        super().__init__(parent)
        self.buttons = buttons
        for b in buttons:
            b.setParent(self)
        self.setFixedHeight(self.H)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        lap = self.H * theme.CUT - self.GAP
        n = len(self.buttons)
        each = (self.width() + lap * (n - 1)) / n
        for i, b in enumerate(self.buttons):
            x = round(i * (each - lap))
            b.setGeometry(x, 0, round(each), self.H)
            b.setMask(QRegion(slab(-1.5, 0, b.width() + 3, self.H, left=i > 0).toPolygon()))


# --- pestaña -------------------------------------------------------------------------------------
class RoulettePage(QWidget):
    pkhex_requested = Signal(object)      # Game: abrir PKHeX con su partida

    def __init__(self, config: Config, parent=None, is_running=None):
        super().__init__(parent)
        self.config = config
        self.is_running = is_running or (lambda game: False)
        self.games: list[Game] = []
        self.applying = False             # una sola escritura a la vez
        self.player = ruleta_sonido.Player()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        left = QWidget()
        root = QVBoxLayout(left)
        root.setContentsMargins(theme.PAD, 20, theme.PAD, 24)
        root.setSpacing(14)
        outer.addWidget(left, 1)
        outer.addWidget(self._build_history())
        root.addLayout(self._build_head())

        body = QHBoxLayout()
        body.setSpacing(36)
        self.cards = {w: RouletteCard(config, w) for w in ruleta.WHEELS}
        self.both_btn = button("Girar las dos", "wheel", "primary", "lg")
        self.both_btn.clicked.connect(self.spin_both)
        for c in self.cards.values():
            c.result.connect(self._on_result)
            c.started.connect(self._sound)
            c.apply_requested.connect(self.apply_result)
            c.wheel.anim.stateChanged.connect(lambda *_: self._refresh_both())
            body.addWidget(c, 1)
        root.addLayout(body, 1)
        # Las tres acciones forman una sola tira, cortada a 20°
        win, lose = (self.cards[w].spin_btn for w in ruleta.WHEELS)
        lose.side, self.both_btn.side = "both", "both"
        self.actions = ActionStrip([win, self.both_btn, lose])
        root.addWidget(self.actions)
        self._fill_history()

    # --- partida a la que se aplican los resultados ---------------------------------------------
    def _build_head(self) -> QHBoxLayout:
        head = QHBoxLayout()
        head.setSpacing(24)
        txt = QVBoxLayout()
        txt.setSpacing(3)
        title = QHBoxLayout()
        title.setSpacing(10)
        title.addWidget(label("Ruleta", "display"))
        self.sound_btn = icon_button("sound", "", "icon")
        self.sound_btn.clicked.connect(self._toggle_sound)
        self._update_sound_btn()
        title.addWidget(self.sound_btn, 0, Qt.AlignVCenter)
        title.addStretch(1)
        txt.addLayout(title)
        txt.addWidget(label("Al acabar un combate del locke, cada uno tira de la suya.", "muted",
                            wrap=True))
        txt.addStretch(1)
        head.addLayout(txt, 1)
        game = QVBoxLayout()
        game.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(label("Tu partida", "h3"))
        self.game_combo = Combo()
        self.game_combo.setMinimumWidth(250)
        self.game_combo.setMinimumContentsLength(20)
        self.game_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.game_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.game_combo.currentIndexChanged.connect(self._on_game_changed)
        row.addWidget(self.game_combo, 1)
        game.addLayout(row)
        under = QHBoxLayout()
        under.setSpacing(12)
        self.game_status = label("", "caption", wrap=True)
        under.addWidget(self.game_status, 1)
        self.pkhex_btn = LinkButton("Abrir en PKHeX", "Editar esta partida con PKHeX (se hace una "
                                                      "copia antes)")
        self.pkhex_btn.clicked.connect(lambda: self.current_game() and
                                       self.pkhex_requested.emit(self.current_game()))
        under.addWidget(self.pkhex_btn)
        game.addLayout(under)
        head.addLayout(game, 1)
        return head

    def set_games(self, games: list[Game]):
        self.games = [g for g in games if g.gen]
        saved = ruleta._store(self.config).get("partida", "")
        cur = self.current_game()
        keep = cur.id if cur else saved
        self.game_combo.blockSignals(True)
        self.game_combo.clear()
        self.game_combo.addItem("Elige una partida", None)
        for g in sorted(self.games, key=lambda g: (g.randomized, g.sort_key)):
            text = g.name or g.title + (", random" if g.randomized else "")
            self.game_combo.addItem(text, g.id)
            if g.id == keep:
                self.game_combo.setCurrentIndex(self.game_combo.count() - 1)
        self.game_combo.blockSignals(False)
        self._on_game_changed()

    def current_game(self) -> Game | None:
        gid = self.game_combo.currentData()
        return next((g for g in self.games if g.id == gid), None)

    def _on_game_changed(self, *_):
        g = self.current_game()
        store = ruleta._store(self.config)
        if g and store.get("partida") != g.id:
            store["partida"] = g.id
            self.config.save()
        self.pkhex_btn.setEnabled(g is not None)
        self._update_game_status()

    def _update_game_status(self):
        g = self.current_game()
        if not g:
            self.game_status.setText("Los premios y castigos se aplican a la partida que elijas.")
            return
        if self.is_running(g):
            self.game_status.setText("En juego. Ciérralo para poder aplicar cambios.")
            return
        path = pkhex.save_file(g, self.config)
        self.game_status.setText(f"Partida: {path.name}" if path else "Aún no hay partida guardada.")

    def apply_result(self, card_: RouletteCard):
        option = card_.current
        if not option or card_.busy:
            return
        action = pkhex.action_for(option)
        if not action:
            return
        if self.applying:
            QMessageBox.information(self, "Un momento", "Espera a que termine de aplicarse la otra "
                                    "ruleta.")
            return
        game = self.current_game()
        if not game:
            QMessageBox.information(self, "Elige tu partida",
                                    "Arriba, en «Tu partida», elige el juego al que aplicar el "
                                    "resultado.")
            self.game_combo.setFocus()
            self.game_combo.showPopup()
            return
        if self.is_running(game):
            QMessageBox.warning(self, "El juego está abierto",
                                f"Cierra {game.title} antes de aplicar cambios: el emulador "
                                "volvería a escribir la partida encima al guardar.\n\n"
                                "Guarda dentro del juego, cierra el emulador y vuelve a pulsar "
                                "Aplicar.")
            return
        ok, why = pkhex.bridge_ready()
        if not ok:
            QMessageBox.warning(self, "Falta PKHeX", why)
            return
        path = pkhex.save_file(game, self.config)
        if not path:
            QMessageBox.information(self, "Sin partida", pkhex.missing_save_hint(game))
            return
        self._set_applying(card_, True)
        self.game_status.setText("Leyendo la partida…")
        run_async(self, lambda: pkhex.load(path),
                  lambda info: self._loaded(card_, option, action, game, path, info),
                  lambda msg: self._failed(card_, "No se pudo leer la partida", msg))

    def _set_applying(self, card_, busy: bool):
        self.applying = busy
        card_.set_busy(busy)
        self._refresh_both()

    def _loaded(self, card_, option, action, game, path, info):
        self._update_game_status()
        if card_.current is not option:
            self._set_applying(card_, False)
            return
        ok, why = pkhex.availability(action, info, game.randomized)
        if not ok:
            self._set_applying(card_, False)
            QMessageBox.information(self, option.name,
                                    f"{why}\n\nEsta vez queda como regla: cumplidla vosotros.")
            return
        dlg = ApplyDialog(option, action, game, info, self)
        if not dlg.exec() or not dlg.action:
            self._set_applying(card_, False)
            return
        if action in pkhex.PENALTIES:
            what = dlg.summary or option.desc or option.name
            if not confirm_penalty(self, what, game.title):
                self._set_applying(card_, False)
                return
        if self.is_running(game):
            self._set_applying(card_, False)
            QMessageBox.warning(self, "El juego está abierto",
                                f"Has abierto {game.title} mientras tanto: ciérralo y vuelve a "
                                "intentarlo.")
            return
        reason = "ruleta"
        self.game_status.setText("Guardando en la partida…")
        entry_id = card_.entry_id
        run_async(self, lambda: pkhex.apply(game, self.config, path, dlg.action, reason),
                  lambda msg: self._applied(card_, option, entry_id, game, msg),
                  lambda msg: self._failed(card_, "No se pudo aplicar", msg))

    def _applied(self, card_, option, entry_id, game, message):
        self._set_applying(card_, False)
        if card_.current is option:
            card_.mark_applied(message)
        if entry_id:
            ruleta.mark_applied(self.config, entry_id, message, game.title)
        self._fill_history()
        self._update_game_status()
        win = self.window()
        if hasattr(win, "statusBar"):
            win.statusBar().showMessage(f"{game.title}: {message}", 8000)

    def _failed(self, card_, title, message):
        self._set_applying(card_, False)
        self._update_game_status()
        QMessageBox.warning(self, title, message)

    def wait_pending(self, timeout_ms: int = 20000):
        for worker, _relay in list(self.__dict__.get("_pk_workers", [])):
            worker.wait(timeout_ms)

    def spin_both(self):
        self.cards["ganador"].spin(9000)
        self.cards["perdedor"].spin(12000)      # el castigo se hace esperar

    # sonido
    def sound_on(self) -> bool:
        return bool(ruleta._store(self.config).get("sonido", True))

    def _toggle_sound(self):
        ruleta._store(self.config)["sonido"] = not self.sound_on()
        self.config.save()
        self._update_sound_btn()
        self.player.play() if self.sound_on() else self.player.silence()

    def _update_sound_btn(self):
        on = self.sound_on()
        self.sound_btn.setIcon(icons.icon("sound" if on else "mute", theme.MUTED,
                                          active=theme.TEXT))
        text = "Quitar el sonido de la ruleta" if on else "Activar el sonido de la ruleta"
        self.sound_btn.setToolTip(text)
        self.sound_btn.setAccessibleName(text)

    def _sound(self, card_: RouletteCard, option: ruleta.Option):
        wheel = card_.wheel
        # «Nada» es mala suerte para el ganador y un alivio para el perdedor
        good = (card_.wheel_name == "ganador") != (option.id in ("nada", "p_nada"))
        track = ruleta_sonido.render(wheel.crossings(), wheel.anim.duration() / 1000,
                                     360 / len(wheel.slots), card_.wheel_name, good)

        def go():                         # ya con la rueda en marcha: se engancha por donde va
            self.player.add(card_.wheel_name, track, wheel.anim.currentTime() / 1000)
            if self.sound_on():
                self.player.play()
        QTimer.singleShot(0, go)

    def stop_sound(self):
        self.player.stop()

    def _refresh_both(self):
        busy = any(c.wheel.spinning() or c.busy for c in self.cards.values())
        self.both_btn.setEnabled(not busy)

    # historial
    def _build_history(self) -> QWidget:
        frame = card()
        frame.setFixedWidth(272)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(20, 22, 10, 0)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label("Historial", "h2"), 1)
        clear = icon_button("trash", "Borrar el historial")
        clear.clicked.connect(self._clear_history)
        head.addWidget(clear)
        head.addSpacing(6)
        lay.addLayout(head)
        self.hist = QListWidget()
        self.hist.setItemDelegate(SpriteRowDelegate(self.hist))
        self.hist.setFocusPolicy(Qt.NoFocus)
        self.hist.setSelectionMode(QListWidget.NoSelection)
        self.hist.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        lay.addWidget(self.hist, 1)
        self.hist_empty = label("Aquí aparecerán las tiradas.", "muted", wrap=True)
        lay.addWidget(self.hist_empty)
        lay.addStretch(0)
        SpriteCache.get().loaded.connect(lambda _k: self._fill_history())
        return frame

    def _fill_history(self):
        self.hist.clear()
        entries = ruleta.history(self.config)
        for h in entries:
            try:
                when = datetime.fromisoformat(h["time"]).strftime("%d/%m %H:%M")
            except (KeyError, ValueError):
                when = ""
            who = ruleta.WHEEL_TITLES.get(h.get("wheel"), "")
            item = QListWidgetItem(h.get("name", "?"))
            item.setData(ROLE_SUB, f"{who}, {when}" if when else who)
            item.setData(ROLE_DEX, h.get("pokemon", ruleta.DITTO))
            item.setData(ROLE_SHINY, h.get("shiny", False))
            item.setData(ROLE_CHECK, bool(h.get("applied")))
            if h.get("applied"):
                item.setToolTip(f"Aplicado a {h.get('game', 'la partida')}:\n{h['applied']}")
            self.hist.addItem(item)
        self.hist_empty.setVisible(not entries)
        self.hist.setVisible(bool(entries))

    def _on_result(self, wheel: str, option):
        self._fill_history()
        panel_store.note_spin(self.config, self.current_game(), ruleta.WHEEL_TITLES.get(wheel, ""),
                              option.name)

    def _clear_history(self):
        if ruleta.history(self.config) and QMessageBox.question(
                self, "Borrar historial", "¿Borrar todas las tiradas del historial?") == QMessageBox.Yes:
            ruleta.clear_history(self.config)
            self._fill_history()


# --- editor de opciones ----------------------------------------------------------------------------
class OptionRow(QWidget):
    changed = Signal()
    removed = Signal(object)

    def __init__(self, opt: ruleta.Option, parent=None):
        super().__init__(parent)
        self.opt = opt
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 6)
        lay.setSpacing(10)
        self.sprite = QLabel()
        self.sprite.setFixedSize(40, 40)
        self.sprite.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.sprite)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.name = QLineEdit(opt.name)
        self.name.setPlaceholderText("Nombre de la opción")
        self.name.textChanged.connect(self._name)
        col.addWidget(self.name)
        who = opt.pokemon_name if not opt.custom else "Ditto, opción tuya"
        col.addWidget(label(who, "faint"))
        lay.addLayout(col, 1)
        self.weight = QDoubleSpinBox()
        self.weight.setRange(0, 100)
        self.weight.setDecimals(1)
        self.weight.setSingleStep(0.5)
        self.weight.setSuffix(" %")
        self.weight.setValue(opt.weight)
        self.weight.setFixedWidth(100)
        self.weight.setToolTip("Peso de la opción. 0 % = no sale en la ruleta.")
        self.weight.valueChanged.connect(self._weight)
        lay.addWidget(self.weight)
        self.real = label("", "caption")
        self.real.setFixedWidth(84)
        self.real.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.real)
        if opt.custom:
            rm = icon_button("trash", "Quitar esta opción")
            rm.clicked.connect(lambda: self.removed.emit(self))
            lay.addWidget(rm)
        else:
            spacer = QWidget()
            spacer.setFixedWidth(34)
            lay.addWidget(spacer)
        self.refresh_sprite()

    def refresh_sprite(self):
        pix = sprite_or_placeholder(self.opt.pokemon, self.opt.shiny,
                                    self.opt.pokemon_name or self.opt.name, 80)
        self.sprite.setPixmap(hidpi(pix, 40))

    def _name(self, t):
        self.opt.name = t.strip() or "Sin nombre"
        self.changed.emit()

    def _weight(self, v):
        self.opt.weight = float(v)
        self.changed.emit()

    def set_real(self, prob: float):
        self.real.setText("no sale" if prob <= 0 else f"sale el {prob * 100:.1f} %")


class OptionsDialog(QDialog):
    def __init__(self, config: Config, wheel: str, parent=None):
        super().__init__(parent)
        self.config = config
        self.wheel = wheel
        self.options = [ruleta.Option(**vars(o)) for o in ruleta.load(config, wheel)]
        self.setWindowTitle(f"Opciones de la ruleta del {ruleta.WHEEL_TITLES[wheel].lower()}")
        theme.dark_title_bar(self)
        self.resize(980, 660)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)
        root.addWidget(label(f"Opciones del {ruleta.WHEEL_TITLES[wheel].lower()}", "h1"))
        root.addWidget(label("Cada opción sale según su porcentaje. Si no suman 100 % se reparte "
                             "en proporción; «sale el…» es la probabilidad real. Las opciones "
                             "al 0 % no aparecen en la ruleta.", "muted", wrap=True))

        body = QHBoxLayout()
        body.setSpacing(18)
        listcard = card()
        ll = QVBoxLayout(listcard)
        ll.setContentsMargins(12, 10, 8, 10)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rows_host = QWidget()
        self.rows = QVBoxLayout(self.rows_host)
        self.rows.setContentsMargins(0, 0, 8, 0)
        self.rows.setSpacing(0)
        self.scroll.setWidget(self.rows_host)
        ll.addWidget(self.scroll, 1)
        body.addWidget(listcard, 1)

        side = QVBoxLayout()
        side.setSpacing(10)
        side.addWidget(label("Vista previa", "h3"))
        self.preview = WheelWidget(interactive=False)
        self.preview.setFixedSize(300, 300)
        side.addWidget(self.preview, 0, Qt.AlignHCenter)
        self.total = label("", "caption", wrap=True)
        side.addWidget(self.total)
        side.addStretch(1)
        add = button("Añadir opción", "plus", tip="Nueva opción (sale con Ditto)")
        add.clicked.connect(self._add)
        reset = button("Restaurar las de serie", "refresh", "ghost")
        reset.clicked.connect(self._reset)
        side.addWidget(add)
        side.addWidget(reset)
        body.addLayout(side)
        root.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = button("Cancelar")
        cancel.clicked.connect(self.reject)
        save = button("Guardar", variant="primary")
        save.clicked.connect(self._save)
        foot.addWidget(cancel)
        foot.addWidget(save)
        root.addLayout(foot)

        self.row_widgets: list[OptionRow] = []
        self._build_rows()
        SpriteCache.get().loaded.connect(self._sprites_arrived)

    def _sprites_arrived(self, _key):
        for r in self.row_widgets:
            r.refresh_sprite()

    def _build_rows(self):
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.row_widgets = []
        for i, opt in enumerate(self.options):
            if i:
                self.rows.addWidget(divider())
            row = OptionRow(opt)
            row.changed.connect(self._refresh)
            row.removed.connect(self._remove)
            self.rows.addWidget(row)
            self.row_widgets.append(row)
        self.rows.addStretch(1)
        self._refresh()

    def _refresh(self):
        probs = ruleta.probabilities(self.options)
        for row, pr in zip(self.row_widgets, probs):
            row.set_real(pr)
        total = sum(o.weight for o in self.options)
        n = len(ruleta.active(self.options))
        slots = len(ruleta.build_slots(self.options))
        self.total.setText(f"Suma de porcentajes: {total:.1f} %"
                           + ("" if abs(total - 100) < 0.05 else " (se reparte en proporción)")
                           + f"<br>{n} opciones activas en {slots} casillas")
        self.total.setTextFormat(Qt.RichText)
        self.preview.set_options(self.options)

    def _add(self):
        self.options.append(ruleta.new_custom())
        self._build_rows()
        QTimer.singleShot(0, lambda: (self.scroll.verticalScrollBar().setValue(
            self.scroll.verticalScrollBar().maximum()), self.row_widgets[-1].name.setFocus(),
            self.row_widgets[-1].name.selectAll()))

    def _remove(self, row: OptionRow):
        self.options = [o for o in self.options if o is not row.opt]
        self._build_rows()

    def _reset(self):
        if QMessageBox.question(self, "Restaurar", "¿Volver a las opciones y porcentajes de serie? "
                                "Se quitarán las opciones que hayas añadido.") == QMessageBox.Yes:
            self.options = ruleta.default_options(self.wheel)
            self._build_rows()

    def _save(self):
        if not ruleta.active(self.options):
            QMessageBox.warning(self, "Sin opciones", "Pon al menos una opción por encima de 0 %.")
            return
        ruleta.save(self.config, self.wheel, self.options)
        self.accept()
