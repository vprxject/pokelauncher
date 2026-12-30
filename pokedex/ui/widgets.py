"""Componentes visuales de PokeLauncher: barra superior, navegación, interruptores,
avisos, secciones plegables y los delegados que pintan las tarjetas de juego."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QEasingCurve, QEvent, QModelIndex, QPointF,
                            QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal, Property)
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel,
                               QListView,
                               QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionComboBox,
                               QStylePainter,
                               QToolButton, QVBoxLayout, QWidget)

from ..romscan import Game
from . import icons, theme
from .covers import cover_for

BRAND = Path(__file__).resolve().parent.parent / "assets" / "brand"


# --- ayudantes ------------------------------------------------------------------------
def label(text: str = "", role: str | None = None, wrap: bool = False, rich: bool = False,
          **kw) -> QLabel:
    lab = QLabel(text, **kw)
    if role:
        lab.setProperty("role", role)
    if wrap:
        lab.setWordWrap(True)
    if rich:
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(True)
    return lab


def chip(text: str, kind: str = "true") -> QLabel:
    """Etiqueta corta. kind: true (neutra) / ok / warn / danger / live."""
    lab = QLabel(text)
    lab.setProperty("chip", kind)
    lab.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return lab


def card(kind: str = "true", name: str | None = None) -> QFrame:
    frame = QFrame()
    frame.setProperty("card", kind)
    if name:
        frame.setObjectName(name)
    return frame


def divider() -> QFrame:
    line = QFrame()
    line.setProperty("divider", "true")
    return line


def slab(x: float, y: float, w: float, h: float, left: bool = False,
         right: bool = True) -> QPolygonF:
    """Rectángulo con uno o los dos lados cortados a 20°, como los brazos de la V.

    El corte va hacia dentro: a la derecha, la esquina de abajo entra; a la izquierda, la de
    arriba. Con los dos queda un paralelogramo."""
    c = h * theme.CUT
    return QPolygonF([QPointF(x + (c if left else 0), y), QPointF(x + w, y),
                      QPointF(x + w - (c if right else 0), y + h), QPointF(x, y + h)])


class CutButton(QPushButton):
    """Botón principal: naranja, texto oscuro y el extremo cortado a 20°."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setProperty("variant", "primary")
        self.icon_name: str | None = None
        self.side = "right"            # lado del corte: "right" | "left" | "both" | "fall" (hacia fuera)
        self.live = False              # encendido: dorado aunque esté desactivado
        self.quiet = False             # hay otra acción más importante en la pantalla
        self.setCursor(Qt.PointingHandCursor)

    def set_icon(self, name: str | None):
        self.icon_name = name
        self.update()

    def set_live(self, on: bool):
        self.live = on
        self.update()

    def set_quiet(self, on: bool):
        self.quiet = on
        self.update()

    def _shape(self, m: float = 0) -> QPolygonF:
        w, h = self.width(), self.height()
        if self.side == "fall":
            c = h * theme.CUT
            return QPolygonF([QPointF(m, m), QPointF(w - c - m, m), QPointF(w - 1.5 * m, h - m),
                              QPointF(m, h - m)])
        return slab(1.5 * m, m, w - 3 * m, h - 2 * m, left=self.side in ("left", "both"),
                    right=self.side != "left")

    def _big(self) -> bool:
        return self.property("scale") == "lg"

    def sizeHint(self) -> QSize:
        h = 52 if self._big() else 36
        w = QFontMetrics(self.font()).horizontalAdvance(self.text()) + 32 + h * theme.CUT
        if self.icon_name:
            w += 30 if self._big() else 24
        return QSize(int(w) + 2, h)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        on = self.isEnabled() or self.live
        quiet = self.quiet and on
        ink = theme.TEXT if quiet else theme.ON_ACCENT if on else theme.FAINT
        fill = (theme.LIVE if self.live else theme.SURFACE_3 if not on else
                (theme.SURFACE_4 if self.underMouse() else theme.SURFACE_3) if quiet else
                theme.ACCENT_PRESSED if self.isDown() else
                theme.ACCENT_HOVER if self.underMouse() else theme.ACCENT)
        left = self.side in ("left", "both")
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fill))
        p.drawPolygon(self._shape())
        if self.property("kbd"):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.TEXT), 2))
            p.drawPolygon(self._shape(1))
        big = self._big()
        cut = h * theme.CUT
        x0 = cut if left else 0
        room = w - cut * (2 if self.side == "both" else 1)
        side = 20 if big else 16
        gap = 10 if big else 8
        tw = p.fontMetrics().horizontalAdvance(self.text())
        total = tw + (side + gap if self.icon_name else 0)
        # Los grandes empiezan por la izquierda, como un titular; los pequeños van centrados
        x = x0 + (20 if big and room - total > 60 else max(8, (room - total) / 2))
        if self.icon_name:
            pix = icons.pixmap(self.icon_name, ink, side)
            p.drawPixmap(QRectF(x, (h - side) / 2, side, side), pix, QRectF(pix.rect()))
            x += side + gap
        p.setPen(QColor(ink))
        p.drawText(QRectF(x, 0, w - x, h - 1), Qt.AlignVCenter | Qt.AlignLeft, self.text())


def button(text: str = "", icon_name: str | None = None, variant: str | None = None,
           size: str | None = None, tip: str = "", icon_color: str | None = None) -> QPushButton:
    if variant == "primary":
        btn = CutButton(text)
        btn.icon_name = icon_name
        if size:
            btn.setProperty("scale", size)
        if tip:
            btn.setToolTip(tip)
        return btn
    btn = QPushButton(text)
    if variant:
        btn.setProperty("variant", variant)
    if size:
        btn.setProperty("scale", size)
    if icon_name:
        color = icon_color or (theme.MUTED if variant == "ghost" else
                               theme.DANGER if variant == "danger" else theme.TEXT)
        btn.setIcon(icons.icon(icon_name, color, active=theme.TEXT if variant == "ghost" else None))
        btn.setIconSize(QSize(18, 18) if size == "lg" else QSize(16, 16))
    if tip:
        btn.setToolTip(tip)
    btn.setCursor(Qt.PointingHandCursor)
    return btn


class Combo(QComboBox):
    """Desplegable que acaba en «…» cuando el texto no cabe (Qt lo corta sin avisar)."""

    def paintEvent(self, _):
        p = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        room = self.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField,
                                           self).width() + 8
        opt.currentText = self.fontMetrics().elidedText(opt.currentText, Qt.ElideRight, room)
        p.drawComplexControl(QStyle.CC_ComboBox, opt)
        p.drawControl(QStyle.CE_ComboBoxLabel, opt)

    def showPopup(self):
        """La lista, tan ancha como su texto más largo. Se mide al abrir, ya con la letra y los márgenes de verdad."""
        view = self.view()
        view.ensurePolished()
        text = max((view.fontMetrics().horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0)
        bar = view.verticalScrollBar().sizeHint().width() if self.count() > self.maxVisibleItems() else 0
        view.setMinimumWidth(max(self.width(), text + bar + 44))
        super().showPopup()


class LinkButton(QAbstractButton):
    """Acción secundaria en texto, con una punta de flecha («Editar partida ›»)."""

    def __init__(self, text: str, tip: str = "", parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setToolTip(tip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFont(theme.text_font(14, 600))
        self.open = False                       # con la punta hacia abajo (desplegado)

    def sizeHint(self) -> QSize:
        return QSize(QFontMetrics(theme.text_font(14, 600)).horizontalAdvance(self.text()) + 28, 30)

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, hover = self.isEnabled(), self.underMouse()
        p.setFont(theme.text_font(14, 600))
        p.setPen(QColor(theme.TEXT if on else theme.FAINT))
        w = p.fontMetrics().horizontalAdvance(self.text())
        p.drawText(QRectF(2, 0, w + 4, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        x, y = w + 13 + (2 if hover and on and not self.open else 0), self.height() / 2 + 1
        p.setPen(QPen(QColor(theme.TEXT if hover and on else theme.MUTED if on else theme.FAINT),
                      1.8))
        pts = ((-4, -2), (0.5, 2.5), (5, -2)) if self.open else ((-2, -5), (3, 0), (-2, 5))
        p.drawPolyline([QPointF(x + a, y + b) for a, b in pts])
        if self.property("kbd"):
            p.setPen(QPen(QColor(theme.TEXT), 2))
            p.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))


def icon_button(icon_name: str, tip: str, variant: str = "ghost") -> QToolButton:
    btn = QToolButton()
    btn.setProperty("variant", variant)
    btn.setIcon(icons.icon(icon_name, theme.MUTED, active=theme.TEXT))
    btn.setIconSize(QSize(18, 18))
    btn.setToolTip(tip)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setAutoRaise(True)
    return btn


def repolish(w: QWidget):
    """Vuelve a aplicar el estilo tras cambiar una propiedad dinámica."""
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def app_icon() -> QIcon:
    """Icono de la ventana y de la barra de tareas: los del kit de V Project."""
    ic = QIcon()
    for size in (16, 32, 48, 512):
        ic.addFile(str(BRAND / f"v-{size}.png"), QSize(size, size))
    return ic


# --- barra superior --------------------------------------------------------------------
class NavButton(QAbstractButton):
    """Pestaña: solo texto; la abierta lleva debajo una barra naranja con el extremo cortado."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.count = 0
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)

    def sizeHint(self) -> QSize:
        w = QFontMetrics(theme.text_font(15, 600)).horizontalAdvance(self.text())
        if self.count:
            w += QFontMetrics(theme.text_font(13)).horizontalAdvance(str(self.count)) + 7
        return QSize(w + 20, 64)

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        w, h = self.width(), self.height()
        p.setFont(theme.text_font(15, 600))
        p.setPen(QColor(theme.TEXT if on or self.underMouse() else theme.MUTED))
        p.drawText(QRectF(10, 0, w - 10, h - 2), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        if self.count:
            x = 10 + p.fontMetrics().horizontalAdvance(self.text()) + 7
            p.setFont(theme.text_font(13))
            p.setPen(QColor(theme.FAINT))
            p.drawText(QRectF(x, 1, w - x, h - 2), Qt.AlignVCenter | Qt.AlignLeft, str(self.count))
        if on:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            bar = slab(6, h - 6, w - 8, 6)
            bar[2] = QPointF(w - 6, h)
            p.drawPolygon(bar)
        if self.property("kbd"):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.TEXT), 2))
            p.drawRect(QRectF(3, 15, w - 6, h - 32))


class NavBar(QWidget):
    """Navegación principal (Biblioteca, Randomizadas…). API parecida a QTabBar."""
    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(6)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[NavButton] = []
        self._group.idClicked.connect(self._clicked)
        self._current = -1

    def addTab(self, text: str) -> int:
        btn = NavButton(text)
        idx = len(self._buttons)
        self._group.addButton(btn, idx)
        self._buttons.append(btn)
        self._lay.addWidget(btn)
        if idx == 0:
            btn.setChecked(True)
            self._current = 0
        return idx

    def count(self) -> int:
        return len(self._buttons)

    def currentIndex(self) -> int:
        return self._current

    def setCurrentIndex(self, i: int):
        if 0 <= i < len(self._buttons) and i != self._current:
            self._buttons[i].setChecked(True)
            self._clicked(i)

    def setTabText(self, i: int, text: str):
        self._buttons[i].setText(text)
        self._buttons[i].updateGeometry()

    def setTabCount(self, i: int, n: int):
        self._buttons[i].count = n
        self._buttons[i].updateGeometry()
        self._buttons[i].update()

    def _clicked(self, i: int):
        if i != self._current:
            self._current = i
            self.currentChanged.emit(i)


class TopBar(QWidget):
    settings_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(64)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.PAD, 0, 20, 0)
        lay.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(32))
        lay.addWidget(logo)
        word = QLabel("PokeLauncher")
        word.setStyleSheet(f'font-family: "{theme.DISPLAY}"; font-size: 19px; font-weight: 700;')
        lay.addWidget(word)
        lay.addSpacing(16)

        self.nav = NavBar()
        lay.addWidget(self.nav)
        lay.addStretch(1)

        self.stats = QLabel(objectName="Stats")
        lay.addWidget(self.stats)
        lay.addSpacing(4)
        self.settings_btn = icon_button("gear", "Ajustes")
        self.settings_btn.setIconSize(QSize(20, 20))
        self.settings_btn.setAccessibleName("Ajustes")
        self.settings_btn.clicked.connect(self.settings_requested)
        lay.addWidget(self.settings_btn)

    def set_subtitle(self, text: str):
        self.stats.setText(text)

    def set_busy(self, busy: bool):
        if busy:
            self.stats.setText("Buscando juegos…")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.stats.setVisible(self.width() >= 1240)      # en ventanas estrechas mandan las pestañas


# --- filtro por generación ------------------------------------------------------------------
class SideItem(QAbstractButton):
    """Filtro de la tira de generaciones: texto y cuántos juegos hay."""

    def __init__(self, text: str, tip: str = "", parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setToolTip(tip)
        self.setAccessibleName(tip or text)
        self.n = 0
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def sizeHint(self) -> QSize:
        w = QFontMetrics(theme.text_font(15, 700)).horizontalAdvance(self.text())
        return QSize(w + QFontMetrics(theme.text_font(13)).horizontalAdvance(str(self.n)) + 38, 34)

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        on, hover = self.isChecked(), self.underMouse()
        shape = slab(1, 1, w - 2, h - 2, left=True, right=True)
        p.setPen(Qt.NoPen)
        if on or hover:
            p.setBrush(QColor(theme.SURFACE_3 if on else theme.SURFACE))
            p.drawPolygon(shape)
        p.setFont(theme.text_font(15, 700))
        p.setPen(QColor(theme.ACCENT_TEXT if on else theme.TEXT if self.n else theme.FAINT))
        tw = p.fontMetrics().horizontalAdvance(self.text())
        p.drawText(QRectF(16, 0, tw + 4, h - 1), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.setFont(theme.text_font(13))
        p.setPen(QColor(theme.MUTED if on else theme.FAINT))
        p.drawText(QRectF(16 + tw + 6, 0, w, h), Qt.AlignVCenter | Qt.AlignLeft, str(self.n))
        if self.property("kbd"):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.TEXT), 2))
            p.drawPolygon(shape)

    def set_count(self, n: int):
        self.n = n
        self.updateGeometry()
        self.update()


class Toast(QLabel):
    """Mensaje breve abajo a la izquierda: aparece cuando pasa algo y se va solo."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFont(theme.text_font(14, 600))
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        parent.installEventFilter(self)
        self.hide()

    def show_text(self, text: str):
        self.setText(text)
        self.setVisible(bool(text))
        if text:
            self._place()

    def _place(self):
        area = self.parentWidget()
        fm = QFontMetrics(theme.text_font(14, 600))
        w = min(area.width() - 40, fm.horizontalAdvance(self.text()) + 60)
        self.setGeometry(0, area.height() - 58, w, 42)
        self.raise_()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self._place()
        return False

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.TEXT))
        p.drawPolygon(slab(0, 0, self.width(), self.height()))
        p.setPen(QColor(theme.ON_ACCENT))
        p.setFont(theme.text_font(14, 600))
        r = QRectF(theme.PAD, 0, self.width() - theme.PAD - 22, self.height() - 1)
        p.drawText(r, Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(self.text(), Qt.ElideRight, int(r.width())))


class CutPanel(QFrame):
    """Plano lateral con el brazo de la V asomando por la esquina."""

    def __init__(self, parent=None, start: float = 0.34, thick: float = 0.22):
        super().__init__(parent)
        self.start, self.thick = start, thick

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        a, b = w * self.start, w * (self.start + self.thick)
        p.fillRect(self.rect(), QColor(theme.SURFACE))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.SURFACE_2))
        p.drawPolygon(QPolygonF([QPointF(a, 0), QPointF(b, 0), QPointF(0, b / theme.CUT),
                                 QPointF(0, a / theme.CUT)]))


# --- interruptor -------------------------------------------------------------------------
class ToggleSwitch(QAbstractButton):
    """Interruptor. Es un QAbstractButton chequeable (toggled, isChecked…)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(48, 26)
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, v: float):
        self._pos = v
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def _animate(self, on: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, on: bool):           # sin animación al cargar valores
        super().setChecked(on)
        self._anim.stop()
        self._pos = 1.0 if on else 0.0
        self.update()

    def sizeHint(self):
        return QSize(48, 26)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t, on = self._pos, self.isEnabled()
        w, h = self.width() - 4, self.height() - 4
        track = theme.mix(theme.SINK, theme.ACCENT if on else theme.SURFACE_4, t)
        edge = theme.mix(theme.BORDER_STRONG if on else theme.BORDER,
                         theme.ACCENT if on else theme.SURFACE_4, t)
        p.setBrush(QColor(track))
        p.setPen(QPen(QColor(edge), 1.2))
        p.drawPolygon(slab(2, 2, w, h, left=True, right=True))
        kh = h - 6
        kw = 17
        x = 2 + 4.5 + (w - kw - 9) * t
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.mix(theme.TEXT, theme.ON_ACCENT, t) if on else theme.FAINT))
        p.drawPolygon(slab(x, 5, kw, kh, left=True, right=True))
        if self.property("kbd"):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.TEXT), 1.6))
            p.drawRect(QRectF(self.rect()).adjusted(0.8, 0.8, -0.8, -0.8))


# --- estado y avisos ----------------------------------------------------------------------
STATE_COLORS = {"ok": theme.GREEN, "warn": theme.WARN, "error": theme.DANGER,
                "busy": theme.BLUE, "idle": theme.FAINT, "live": theme.LIVE}


class StatusDot(QWidget):
    def __init__(self, state: str = "idle", parent=None):
        super().__init__(parent)
        self.state = state
        self.setFixedSize(12, 12)

    def set_state(self, state: str):
        self.state = state
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(STATE_COLORS.get(self.state, theme.FAINT))
        p.setPen(QPen(col, 2) if self.state == "idle" else Qt.NoPen)
        p.setBrush(Qt.NoBrush if self.state == "idle" else col)
        p.drawPolygon(slab(1.5, 1.5, 9, 9, left=True, right=True))


class Callout(QFrame):
    """Aviso con icono: info / warn / ok / error."""
    ICONS = {"info": ("info", theme.BLUE), "warn": ("warn", theme.WARN),
             "ok": ("check", theme.GREEN), "error": ("x", theme.DANGER)}

    def __init__(self, kind: str = "info", text: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignTop)
        self.icon.setFixedWidth(18)
        self.text = label(text, wrap=True, rich=True)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        lay.addWidget(self.text, 1)
        self.set_kind(kind)

    def set_kind(self, kind: str):
        self.setProperty("callout", kind)
        name, color = self.ICONS[kind]
        self.icon.setPixmap(icons.pixmap(name, color, 17))
        repolish(self)

    def set_text(self, text: str):
        self.text.setText(text)
        QTimer.singleShot(0, self._fit)

    # Un QLabel con saltos de línea no siempre recibe la altura que necesita (sobre todo en
    # columnas estrechas o con escalado de Windows): se calcula aquí según el ancho real.
    def _fit(self):
        w = self.text.width()
        if w > 0:
            was = self.text.minimumHeight()
            self.text.setMinimumHeight(0)         # si no, nunca encoge al poner un texto corto
            h = self.text.heightForWidth(w)
            self.text.setMinimumHeight(h if h > 0 else was)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._fit)


class Collapsible(QWidget):
    """Cabecera clicable con flecha que muestra u oculta un contenido."""
    toggled = Signal(bool)

    def __init__(self, title: str, content: QWidget, expanded: bool = False, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.head = LinkButton(title)
        self.head.setCheckable(True)
        self.head.toggled.connect(self.set_expanded)
        lay.addWidget(self.head, 0, Qt.AlignLeft)
        self.content = content
        lay.addWidget(content)
        self.set_expanded(expanded)

    def set_expanded(self, on: bool):
        self.head.blockSignals(True)
        self.head.setChecked(on)
        self.head.blockSignals(False)
        self.head.open = on
        self.head.update()
        self.content.setVisible(on)
        self.toggled.emit(on)

    def is_expanded(self) -> bool:
        return self.head.isChecked()


class SectionTitle(QWidget):
    """«① Título» con un widget opcional a la derecha."""

    def __init__(self, step: str | None, title: str, right: QWidget | None = None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        if step:
            lay.addWidget(label(step, "step"))
        lay.addWidget(label(title, "h2"))
        lay.addStretch(1)
        if right is not None:
            lay.addWidget(right)


class CategoryDelegate(QStyledItemDelegate):
    """Índice de apartados; a la derecha, cuántas opciones has cambiado en cada uno."""
    CountRole = Qt.UserRole + 1

    def __init__(self, parent=None, inset: int = 16):
        super().__init__(parent)
        self.inset = inset

    def sizeHint(self, option, index):
        return QSize(140, 38)

    def paint(self, p: QPainter, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect)
        selected = bool(option.state & QStyle.State_Selected)
        if selected or option.state & QStyle.State_MouseOver:
            p.fillRect(r, QColor(theme.SURFACE_3 if selected else theme.SURFACE))
        if selected:
            p.fillRect(QRectF(r.x(), r.y(), 4, r.height()), QColor(theme.ACCENT))
        p.setFont(theme.text_font(14, 600))
        p.setPen(QColor(theme.TEXT if selected else theme.MUTED))
        p.drawText(r.adjusted(self.inset, 0, -30, 0), Qt.AlignVCenter | Qt.AlignLeft, index.data())
        n = index.data(self.CountRole) or 0
        if n:
            p.setFont(theme.text_font(13, 600))
            p.setPen(QColor(theme.ACCENT_TEXT))
            p.drawText(r.adjusted(0, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight, str(n))
        p.restore()


# --- biblioteca: modelo y delegados ----------------------------------------------------------
class GameListModel(QAbstractListModel):
    GameRole = Qt.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.games: list[Game] = []

    def set_games(self, games: list[Game]):
        self.beginResetModel()
        self.games = list(games)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.games)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        game = self.games[index.row()]
        if role == Qt.DisplayRole:
            return game.title
        if role == Qt.ToolTipRole:
            return f"{game.title}\n{game.platform_name}\n{game.rom_path.name}"
        if role == self.GameRole:
            return game
        return None

    def refresh(self, game: Game):
        for row, g in enumerate(self.games):
            if g.id == game.id:
                idx = self.index(row)
                self.dataChanged.emit(idx, idx)


def short_name(title: str) -> str:
    return title.replace("Pokémon ", "").replace("Edición ", "")


def short_title(game: Game) -> str:
    return short_name(game.title)


def display_title(game: Game) -> str:
    """El nombre que le puso el jugador o, si no tiene, el del juego."""
    return game.name or short_title(game)


def draw_cover(p: QPainter, game: Game, x: float, bottom: float, w: float, h: float,
               center: bool = False) -> QRectF:
    """Pinta la portada entera (sin recortar) apoyada en `bottom`. Devuelve dónde ha quedado."""
    pix = cover_for(game)
    k = min(w / pix.width(), h / pix.height())
    cw, ch = pix.width() * k, pix.height() * k
    r = QRectF(x + ((w - cw) / 2 if center else 0), bottom - ch, cw, ch)
    ratio = p.device().devicePixelRatioF()
    small = pix.scaled(QSize(round(cw * ratio), round(ch * ratio)), Qt.IgnoreAspectRatio,
                       Qt.SmoothTransformation)
    p.drawPixmap(r, small, QRectF(small.rect()))
    return r


def subtitle(game: Game) -> str:
    """«Game Boy Advance, tercera generación»."""
    names = ("", "primera", "segunda", "tercera", "cuarta", "quinta", "sexta", "séptima",
             "octava", "novena")
    return game.platform_name + (f", {names[game.gen]} generación" if game.gen else "")


class GameGrid(QListView):
    """Rejilla de portadas: reparte el ancho para que las filas lleguen de borde a borde."""
    GUTTER, WISH, TEXT_H = 20, 176, 74

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cover = 170
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setSelectionMode(QListView.SingleSelection)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.verticalScrollBar().setSingleStep(24)

    def resizeEvent(self, e):
        room = self.width() - 18                     # siempre con sitio para la barra
        cols = max(1, room // self.WISH)
        self.cover = room // cols - self.GUTTER
        size = QSize(room // cols, self.cover + self.TEXT_H)
        if self.gridSize() != size:
            self.setGridSize(size)
        super().resizeEvent(e)


class GameCardDelegate(QStyledItemDelegate):
    """Portada entera, título y consola. La elegida lleva marco naranja y esquina de jugar."""
    LEFT, TOP = 7, 8

    def __init__(self, parent=None, running=None):
        super().__init__(parent)
        self.running = running if running is not None else set()

    def sizeHint(self, option, index):
        return self.parent().gridSize()

    def paint(self, p: QPainter, option, index):
        game: Game = index.data(GameListModel.GameRole)
        if game is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        size = self.parent().cover
        x, y = option.rect.x() + self.LEFT, option.rect.y() + self.TOP
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        live = game.id in self.running
        r = draw_cover(p, game, x, y + size, size, size)

        if selected or hover:
            color = QColor(theme.ACCENT if selected else theme.BORDER_STRONG)
            wide = 4 if selected else 2
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color, wide, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
            g = 2 + wide / 2
            frame = r.adjusted(-g, -g, g, g)
            p.drawRect(frame)
            if selected and not live:                # esquina cortada: doble clic para jugar
                bx, by = frame.right(), frame.bottom()
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawPolygon(QPolygonF([QPointF(bx, by - 44), QPointF(bx, by),
                                         QPointF(bx - 44, by)]))
                name = "download" if game.is_cia else "play"
                pix = icons.pixmap(name, theme.ON_ACCENT, 15)
                p.drawPixmap(QRectF(bx - 19, by - 19, 15, 15), pix, QRectF(pix.rect()))
        if live:
            self._flag(p, r, "En juego", theme.LIVE, theme.ON_ACCENT)
        elif game.is_cia:
            self._flag(p, r, "Sin instalar", theme.SINK, theme.TEXT)

        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.text_font(15, 600))
        ty = y + size + 11
        p.drawText(QRectF(x, ty, size, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(display_title(game), Qt.ElideRight, size))
        p.setFont(theme.text_font(13))
        p.setPen(QColor(theme.LIVE if live else theme.FAINT))
        sub = f"Semilla {game.rando.get('seed', '?')}" if game.randomized else game.platform_name
        if game.name:
            sub = short_title(game)
        p.drawText(QRectF(x, ty + 20, size, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(sub, Qt.ElideRight, size))
        p.restore()

    @staticmethod
    def _flag(p: QPainter, cover: QRectF, text: str, fill: str, ink: str):
        p.setFont(theme.text_font(13, 700))
        w = p.fontMetrics().horizontalAdvance(text) + 27
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fill))
        p.drawPolygon(slab(cover.x(), cover.y(), w, 26))
        p.setPen(QColor(ink))
        p.drawText(QRectF(cover.x() + 9, cover.y(), w, 25), Qt.AlignLeft | Qt.AlignVCenter, text)


class GameRowDelegate(QStyledItemDelegate):
    """Fila compacta (miniatura + título + consola) para listas de selección."""
    HEIGHT = 62

    def sizeHint(self, option, index):
        return QSize(200, self.HEIGHT)

    def paint(self, p: QPainter, option, index):
        game: Game = index.data(GameListModel.GameRole)
        if game is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(option.rect)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if selected or hover:
            p.fillRect(r, QColor(theme.SURFACE_3 if selected else theme.SURFACE_2))
        if selected:
            p.fillRect(QRectF(r.x(), r.y(), 4, r.height()), QColor(theme.ACCENT))
        draw_cover(p, game, r.x() + 14, r.y() + 55, 48, 48, center=True)
        x = r.x() + 14 + 48 + 13
        w = r.right() - x - 8
        p.setFont(theme.text_font(14, 600))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(x, r.y() + 12, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(short_title(game), Qt.ElideRight, int(w)))
        p.setFont(theme.text_font(13))
        p.setPen(QColor(theme.MUTED if selected else theme.FAINT))
        p.drawText(QRectF(x, r.y() + 32, w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(game.platform_name, Qt.ElideRight, int(w)))
        p.restore()


def cover_pixmap(game: Game, w: int, h: int) -> QPixmap:
    """La portada entera, lo más grande que quepa en w×h."""
    pix = cover_for(game).scaled(QSize(w * 2, h * 2), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pix.setDevicePixelRatio(2.0)
    return pix
