"""Sistema visual de PokeLauncher: colores, tipografía, formas y hoja de estilos.

La idea es «el corte de la V»: planos oscuros y macizos, sin bordes, cortados a 20° (el ángulo
interior de la V de V Project), y un solo punto cálido. Todo sale de este archivo:

- ACCENT (naranja): la acción principal y lo seleccionado. Nada más.
- LIVE (dorado): lo que está encendido ahora mismo (juego en marcha, sala abierta, ruleta
  girando). No se usa para decorar ni para avisos.
- DANGER (rosa): errores y acciones que quitan algo. Siempre contorno e icono, nunca relleno.
- WARN (arena): avisos, siempre con triángulo.

Componentes en widgets.py: button() (con variant="primary" lleva el corte), icon_button(),
Callout, chip(), CutPanel… Textos: QLabel[role="display" | "h1" | "h2" | "h3" | "muted" |
"caption" | "faint" | "eyebrow"].

Las flechas de los desplegables y las casillas son imágenes que se generan al arrancar
(QSS solo acepta archivos), en una carpeta temporal.
"""
from __future__ import annotations

import math
import tempfile
from pathlib import Path

# --- paleta ---------------------------------------------------------------------------
# Noche: escala propia a partir del fondo de V Project (#1B1B2F)
SINK = "#131322"          # hundido: barra superior, campos, registros
BG = "#1B1B2F"            # la ventana
BG_CUT = "#212139"        # corte tenue sobre el fondo
SURFACE = "#25253E"       # planos
SURFACE_2 = "#2B2B48"     # algo más alto: filas al pasar el ratón
SURFACE_3 = "#343455"     # botones y selección suave
SURFACE_4 = "#40406A"     # botones al pasar el ratón
BORDER = "#3A3A5C"        # separadores
BORDER_STRONG = "#716D96"  # contorno de campos (3:1 sobre el fondo)
TEXT = "#F6F3EE"
MUTED = "#B9B5CF"
FAINT = "#9A96B8"

ACCENT = "#F2552C"        # brasa: la V
ACCENT_HOVER = "#FF6E47"
ACCENT_PRESSED = "#D9451D"
ACCENT_TEXT = "#FF7F59"   # naranja legible como texto
ON_ACCENT = "#1B1B2F"     # texto sobre naranja o dorado (4,9:1)
LIVE = "#FFB224"          # llama: encendido ahora mismo
DANGER = "#FF7E9D"
WARN = "#E6D9A8"
GREEN = "#5FD0A5"
BLUE = "#8FB2FF"
WHITE = "#FFFFFF"
EGG, EGG_SPOT = "#F3EBD9", "#6FBF73"      # el huevo que se dibuja sin imagen

FONT = '"Archivo PL", "Segoe UI", "Noto Sans", sans-serif'
FONT_FAMILY = "Archivo PL"
DISPLAY = "Archivo PL Ancha"       # títulos: ancha y gruesa, como la V
MONO = '"Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace'

# --- formas y espacios ------------------------------------------------------------------
CUT = math.tan(math.radians(20))   # px que avanza el corte por cada px de alto
RADIUS = 3                         # controles; los planos no llevan radio
GAP = 8
PAD = 28                           # margen de las pantallas

# Casillas de la ruleta: tonos vivos que conviven con la noche, todos con texto blanco legible
SLOTS = ["#C8443F", "#3266C4", "#23835F", "#A8641C", "#7650C4", "#1C7F92",
         "#B2417B", "#587F2A", "#BF5230", "#4A58C2", "#8B6A24", "#26797B",
         "#93409F", "#35719F", "#A64D3A", "#3F8347", "#7F55AB", "#AC5478"]


def mix(a: str, b: str, t: float) -> str:
    """Color entre `a` y `b` (t = 0…1)."""
    x = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    y = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(m + (n - m) * t):02X}" for m, n in zip(x, y))


def tint(color: str) -> str:
    """Fondo de un aviso de ese color: el plano, apenas teñido."""
    return mix(SURFACE, color, 0.16)


def display_font(px: int):
    from PySide6.QtGui import QFont
    f = QFont(DISPLAY)
    f.setPixelSize(px)
    f.setWeight(QFont.Bold)
    return f


def text_font(px: int, weight: int = 400):
    from PySide6.QtGui import QFont
    f = QFont(FONT_FAMILY)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def load_fonts():
    """Archivo (licencia OFL) va dentro de la app; si no se puede cargar, se usa Segoe UI."""
    from PySide6.QtGui import QFontDatabase
    for f in sorted((Path(__file__).resolve().parent.parent / "assets" / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


_assets: Path | None = None


def _make_assets() -> Path:
    """Dibuja las imágenes pequeñas que usa la hoja de estilos (flechas, check)."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap

    folder = Path(tempfile.mkdtemp(prefix="pokelauncher-ui-"))

    def chevron(name: str, color: str, down: bool = True, size: int = 12):
        pix = QPixmap(size * 2, size * 2)          # @2x para pantallas con escalado
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color), 3.2, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin)
        p.setPen(pen)
        path = QPainterPath()
        s = size * 2
        if down:
            path.moveTo(s * 0.25, s * 0.38)
            path.lineTo(s * 0.5, s * 0.63)
            path.lineTo(s * 0.75, s * 0.38)
        else:
            path.moveTo(s * 0.25, s * 0.62)
            path.lineTo(s * 0.5, s * 0.37)
            path.lineTo(s * 0.75, s * 0.62)
        p.drawPath(path)
        p.end()
        pix.save(str(folder / f"{name}.png"))

    def check(name: str, color: str, size: int = 14):
        pix = QPixmap(size * 2, size * 2)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 3.6, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin))
        s = size * 2
        path = QPainterPath(QPointF(s * 0.24, s * 0.52))
        path.lineTo(s * 0.43, s * 0.7)
        path.lineTo(s * 0.78, s * 0.32)
        p.drawPath(path)
        p.end()
        pix.save(str(folder / f"{name}.png"))

    chevron("down", MUTED)
    chevron("down-disabled", FAINT)
    chevron("up", MUTED, down=False)
    chevron("up-disabled", FAINT, down=False)
    check("check", ON_ACCENT)
    return folder


def stylesheet() -> str:
    """Hoja de estilos completa. Llamar después de crear la QApplication."""
    global _assets
    if _assets is None:
        _assets = _make_assets()
    a = _assets.as_posix()
    callouts = "\n".join(
        f'QFrame[callout="{k}"] {{ background: {tint(c)}; border: none; border-radius: 0; }}'
        for k, c in (("info", BLUE), ("warn", WARN), ("ok", GREEN), ("error", DANGER), ("live", LIVE)))
    return f"""
* {{ font-family: {FONT}; font-size: 10.5pt; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QToolTip {{
    background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; padding: 6px 8px;
}}

/* --- textos ------------------------------------------------------------------- */
QLabel {{ background: transparent; }}
QLabel[role="display"] {{ font-family: "{DISPLAY}"; font-size: 22pt; font-weight: 700; }}
QLabel[role="h1"] {{ font-family: "{DISPLAY}"; font-size: 17pt; font-weight: 700; }}
QLabel[role="h2"] {{ font-family: "{DISPLAY}"; font-size: 13pt; font-weight: 700; }}
QLabel[role="h3"] {{ font-size: 10.5pt; font-weight: 600; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="caption"] {{ color: {MUTED}; font-size: 9.5pt; }}
QLabel[role="faint"] {{ color: {FAINT}; font-size: 9.5pt; }}
QLabel[role="eyebrow"] {{ color: {MUTED}; font-size: 10pt; font-weight: 600; }}
QLabel[role="value"] {{ color: {TEXT}; }}
QLabel[role="live"] {{ color: {LIVE}; font-weight: 600; }}
QLabel[role="step"] {{
    font-family: "{DISPLAY}"; font-size: 13pt; font-weight: 700; color: {FAINT};
}}
QLabel:disabled {{ color: {FAINT}; }}
QLabel[chip="true"] {{ background: {SURFACE_3}; color: {TEXT}; padding: 3px 8px; font-size: 9pt; font-weight: 600; }}
QLabel[chip="ok"] {{ background: {tint(GREEN)}; color: {GREEN}; padding: 3px 8px; font-size: 9pt; font-weight: 600; }}
QLabel[chip="danger"] {{ background: {tint(DANGER)}; color: {DANGER}; padding: 3px 8px; font-size: 9pt; font-weight: 600; }}
QLabel[chip="warn"] {{ background: {tint(WARN)}; color: {WARN}; padding: 3px 8px; font-size: 9pt; font-weight: 600; }}
QLabel[chip="live"] {{ background: {LIVE}; color: {ON_ACCENT}; padding: 3px 8px; font-size: 9pt; font-weight: 700; }}

/* --- planos ------------------------------------------------------------------- */
QFrame[card="true"] {{ background: {SURFACE}; border: none; }}
QFrame[card="inset"] {{ background: {SURFACE_2}; border: none; }}
QFrame[card="sink"] {{ background: {SINK}; border: none; }}
QFrame[divider="true"] {{ background: {BORDER}; border: none; max-height: 1px; min-height: 1px; }}
{callouts}

/* --- barra superior ----------------------------------------------------------- */
#TopBar {{ background: {SINK}; border: none; }}
#TopBar QLabel#Stats {{ color: {FAINT}; font-size: 10pt; }}

/* --- botones ------------------------------------------------------------------ */
QPushButton, QToolButton {{
    background: {SURFACE_3}; color: {TEXT}; border: 2px solid {SURFACE_3};
    border-radius: {RADIUS}px; padding: 6px 13px; font-weight: 600;
}}
QPushButton:hover, QToolButton:hover {{ background: {SURFACE_4}; border-color: {SURFACE_4}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {BORDER}; border-color: {BORDER}; }}
QPushButton:disabled, QToolButton:disabled {{
    background: {SURFACE_2}; color: {FAINT}; border-color: {SURFACE_2};
}}
QPushButton:focus {{ outline: none; }}
QPushButton[kbd="true"], QToolButton[kbd="true"] {{ border-color: {TEXT}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

QPushButton[variant="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; color: {ON_ACCENT}; font-weight: 700; }}
QPushButton[variant="primary"]:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton[variant="primary"][kbd="true"] {{ border-color: {TEXT}; }}
QPushButton[scale="lg"] {{ font-size: 17px; font-weight: 700; }}

QPushButton[variant="ghost"], QToolButton[variant="ghost"] {{
    background: transparent; border-color: transparent; color: {TEXT}; padding: 6px 8px;
}}
QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover {{ background: {SURFACE_3}; }}
QPushButton[variant="ghost"]:disabled, QToolButton[variant="ghost"]:disabled {{ color: {FAINT}; }}
QPushButton[variant="ghost"][kbd="true"], QToolButton[variant="ghost"][kbd="true"] {{ border-color: {TEXT}; }}
QPushButton[variant="danger"] {{ background: transparent; border: 2px solid {DANGER}; color: {DANGER}; }}
QPushButton[variant="danger"]:hover {{ background: {tint(DANGER)}; }}
QPushButton[variant="danger"]:disabled {{ border-color: {BORDER}; color: {FAINT}; }}
QPushButton[variant="danger"][kbd="true"] {{ border-color: {TEXT}; }}
QPushButton[variant="icon"], QToolButton[variant="icon"] {{ padding: 6px; min-width: 22px; }}

/* --- campos ------------------------------------------------------------------- */
QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit, QTextEdit, QTextBrowser {{
    background: {SINK}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS}px; padding: 7px 10px; selection-background-color: {ACCENT};
    selection-color: {ON_ACCENT}; placeholder-text-color: {FAINT};
}}
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover, QPlainTextEdit:hover {{ border-color: {MUTED}; }}
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 2px solid {TEXT}; padding: 6px 9px;
}}
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled, QPlainTextEdit:disabled {{
    color: {FAINT}; background: transparent; border-color: {BORDER};
}}
QAbstractSpinBox QLineEdit, QAbstractSpinBox QLineEdit:focus {{ background: transparent; border: none; padding: 0; }}
QTextBrowser, QTextBrowser:focus {{ border: none; padding: 14px 16px; }}
QLineEdit[readOnly="true"] {{ background: {SINK}; }}
/* popup 0: lista normal bajo el campo. Con la otra, en Windows las flechas de desplazar tapaban opciones */
QComboBox {{ padding-right: 28px; combobox-popup: 0; }}
QComboBox:focus {{ padding-right: 27px; }}
QComboBox::drop-down {{ border: none; width: 26px; subcontrol-position: center right; right: 4px; }}
QComboBox::down-arrow {{ image: url({a}/down.png); width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ image: url({a}/down-disabled.png); }}
QComboBox QAbstractItemView {{
    background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; border-radius: 0;
    padding: 4px; outline: none; selection-background-color: {SURFACE_4}; selection-color: {TEXT};
}}
QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 0 8px; }}
QAbstractSpinBox {{ padding-right: 24px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    background: transparent; border: none; width: 20px; subcontrol-origin: border;
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; margin: 3px 3px 0 0; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; margin: 0 3px 3px 0; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {SURFACE_3}; }}
QAbstractSpinBox::up-arrow {{ image: url({a}/up.png); width: 10px; height: 10px; }}
QAbstractSpinBox::down-arrow {{ image: url({a}/down.png); width: 10px; height: 10px; }}
QAbstractSpinBox::up-arrow:disabled {{ image: url({a}/up-disabled.png); }}
QAbstractSpinBox::down-arrow:disabled {{ image: url({a}/down-disabled.png); }}

QCheckBox {{ spacing: 9px; background: transparent; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 2px; border: 1px solid {BORDER_STRONG}; background: {SINK};
}}
QCheckBox::indicator:hover {{ border-color: {MUTED}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({a}/check.png); }}
QCheckBox::indicator:disabled {{ background: transparent; border-color: {BORDER}; }}
QCheckBox[kbd="true"]::indicator {{ border: 2px solid {TEXT}; }}

#Log, QPlainTextEdit#Log {{
    background: {SINK}; color: {MUTED}; border: none; font-family: {MONO}; font-size: 9pt; padding: 8px;
}}
#Mono {{ font-family: {MONO}; font-size: 10pt; }}

QSlider::groove:horizontal {{ height: 4px; background: {SURFACE_4}; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 10px; height: 18px; margin: -7px 0; border-radius: 2px; }}
QSlider[neutral="true"]::sub-page:horizontal {{ background: {SURFACE_4}; }}
QSlider::sub-page:horizontal:disabled {{ background: {BORDER}; }}
QSlider::handle:horizontal:disabled {{ background: {FAINT}; }}
QSlider[kbd="true"]::handle:horizontal {{ background: {WHITE}; border: 2px solid {ACCENT_TEXT}; }}

QProgressBar {{
    background: {SURFACE_3}; border: none; max-height: 6px; min-height: 6px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {LIVE}; }}

/* --- listas ------------------------------------------------------------------- */
QListView, QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget#CategoryList::item {{ color: {MUTED}; padding: 9px 12px; }}
QListWidget#CategoryList::item:hover {{ background: {SURFACE_2}; color: {TEXT}; }}
QListWidget#CategoryList::item:selected {{ background: {SURFACE_3}; color: {TEXT}; }}
QListWidget[plain="true"] {{ background: {SURFACE}; }}
QListWidget[plain="true"]::item {{ padding: 12px 14px; border-bottom: 1px solid {BORDER}; }}
QListWidget[plain="true"]::item:hover {{ background: {SURFACE_2}; }}
QListWidget[plain="true"]::item:selected {{ background: {SURFACE_4}; color: {TEXT}; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {SURFACE_4}; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {BORDER_STRONG}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {SURFACE_4}; min-width: 36px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* --- elegir uno del equipo o una estadística (premios de la ruleta) --------------- */
QPushButton#PartyCard, QPushButton#StatCard {{
    background: {SURFACE}; border: 2px solid {SURFACE}; text-align: left; padding: 6px 12px;
}}
QPushButton#StatCard {{ text-align: center; font-weight: 600; }}
QPushButton#PartyCard:hover, QPushButton#StatCard:hover {{ background: {SURFACE_2}; border-color: {SURFACE_2}; }}
QPushButton#PartyCard:checked, QPushButton#StatCard:checked {{ background: {SURFACE_3}; border-color: {ACCENT}; }}
QPushButton#PartyCard:disabled, QPushButton#StatCard:disabled {{ background: transparent; color: {FAINT}; border-color: {BORDER}; }}
QPushButton#PartyCard[kbd="true"], QPushButton#StatCard[kbd="true"] {{ border-color: {TEXT}; }}

/* --- menús, diálogos, barra de estado ------------------------------------------- */
QMenu {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; padding: 5px; }}
QMenu::item {{ padding: 8px 24px 8px 14px; }}
QMenu::item:selected {{ background: {SURFACE_4}; }}
QMenu::item:disabled {{ color: {FAINT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 6px; }}
/* Sin min-width en el texto: con él, Qt cree que cabe en una línea y lo corta */
QMessageBox QLabel {{ color: {TEXT}; }}
QMessageBox QPushButton {{ min-width: 84px; padding: 8px 16px; }}
QMessageBox QPushButton:default {{ background: {ACCENT}; border-color: {ACCENT}; color: {ON_ACCENT}; font-weight: 700; }}
QMessageBox QPushButton:default:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
/* Castigos y borrados: la salida segura va marcada con el foco y lo peligroso, en contorno */
QMessageBox[danger="true"] QPushButton:default {{ background: {SURFACE_3}; border-color: {TEXT}; color: {TEXT}; }}
QMessageBox[danger="true"] QPushButton:default:hover {{ background: {SURFACE_4}; }}
QStatusBar {{ background: {SINK}; color: {FAINT}; border: none; font-size: 9.5pt; }}
QStatusBar::item {{ border: none; }}
QSplitter::handle {{ background: transparent; }}
"""


def dialog_glyph(dialog, layout, name: str, color: str = BLUE):
    """Diálogos cortos: el icono en su bloque a la izquierda y el contenido a su derecha."""
    dialog.setProperty("glyph", name)
    dialog.setProperty("tone", color)
    dialog.setProperty("wedge", 82)
    layout.setContentsMargins(100, 24, 28, 24)


def danger_box(box, *buttons):
    """Mensaje de algo que quita cosas: bloque rosa y sus botones en contorno."""
    box.setProperty("tone", DANGER)
    box.setProperty("danger", True)
    for b in buttons:
        b.setProperty("variant", "danger")
        b.style().unpolish(b)
        b.style().polish(b)


_guard = None


def paint_dialog(dialog):
    """Fondo de los diálogos: la noche con un corte tenue. Los mensajes llevan a la izquierda
    el bloque con su icono."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPainter, QPolygonF
    from PySide6.QtWidgets import QLabel, QMessageBox

    p = QPainter(dialog)
    w, h = dialog.width(), dialog.height()
    p.fillRect(dialog.rect(), QColor(BG))
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    icon = dialog.findChild(QLabel, "qt_msgboxex_icon_label") if isinstance(dialog, QMessageBox) \
        else None
    right, color = dialog.property("wedge"), dialog.property("tone")
    if icon is not None and icon.isVisible():
        color = color or {QMessageBox.Warning: WARN,
                          QMessageBox.Critical: DANGER}.get(dialog.icon(), BLUE)
        right = icon.geometry().right() + 16
    if right:                                        # bloque del icono, cortado a 20°
        p.setBrush(QColor(tint(str(color or BLUE))))
        low = min(h, right / CUT)
        p.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(right, 0),
                                 QPointF(right - low * CUT, low), QPointF(0, low)]))
        glyph = dialog.property("glyph")
        if glyph:
            from . import icons
            p.drawPixmap(24, 24, icons.pixmap(str(glyph), str(color or BLUE), 32))
    else:
        p.setBrush(QColor(BG_CUT))
        p.drawPolygon(QPolygonF([QPointF(w - 40, 0), QPointF(w, 0), QPointF(w, h),
                                 QPointF(w - 40 - h * CUT, h)]))
    p.end()


def _make_guard():
    """Filtro global de la aplicación:

    - La rueda del ratón no cambia números, desplegables ni deslizadores (pasaba sin querer al
      hacer scroll por una lista): el giro se manda a la lista que los contiene.
    - El contorno de foco solo sale al moverse con el teclado (propiedad «kbd»).
    - Los diálogos llevan el fondo con el corte, y los mensajes, su icono y botones en español.
    """
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtWidgets import (QAbstractButton, QAbstractScrollArea, QAbstractSpinBox,
                                   QApplication, QComboBox, QDialog, QMessageBox, QSlider)

    spanish = {QMessageBox.Ok: "Aceptar", QMessageBox.Cancel: "Cancelar", QMessageBox.Yes: "Sí",
               QMessageBox.No: "No", QMessageBox.Ignore: "Seguir igualmente",
               QMessageBox.Close: "Cerrar"}
    english = {"ok", "cancel", "yes", "no", "ignore", "close"}
    by_key = (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
    drawn = {QMessageBox.Information: ("info", BLUE), QMessageBox.Question: ("question", BLUE),
             QMessageBox.Warning: ("warn", WARN), QMessageBox.Critical: ("x", DANGER)}

    def ring(obj, on: bool):
        if bool(obj.property("kbd")) != on:
            obj.setProperty("kbd", on)
            obj.style().unpolish(obj)
            obj.style().polish(obj)
            obj.update()

    class Guard(QObject):
        def eventFilter(self, obj, event):
            kind = event.type()
            if kind == QEvent.Paint and isinstance(obj, QDialog):
                paint_dialog(obj)
                return True
            if kind == QEvent.Show and isinstance(obj, QMessageBox):
                if obj.layout() is not None:
                    obj.layout().setContentsMargins(22, 22, 26, 20)
                    obj.layout().setHorizontalSpacing(26)
                    obj.layout().setVerticalSpacing(18)
                for std, text in spanish.items():
                    b = obj.button(std)
                    if b is not None and b.text().replace("&", "").lower() in english:
                        b.setText(text)
                if obj.icon() in drawn:
                    from . import icons
                    name, color = drawn[obj.icon()]
                    lab = obj.findChild(QObject, "qt_msgboxex_icon_label")
                    if lab is not None:
                        lab.setPixmap(icons.pixmap(name, obj.property("tone") or color, 40))
                return False
            if kind in (QEvent.FocusIn, QEvent.FocusOut) and isinstance(obj, (QAbstractButton,
                                                                              QSlider)):
                ring(obj, kind == QEvent.FocusIn and event.reason() in by_key)
                return False
            if kind == QEvent.Wheel and isinstance(obj, (QAbstractSpinBox, QComboBox, QSlider)):
                area = obj.parent()
                while area is not None and not isinstance(area, QAbstractScrollArea):
                    area = area.parent()
                if area is not None:
                    QApplication.sendEvent(area.verticalScrollBar(), event)
                return True
            return False

    return Guard()


def apply(app):
    """Estilo Fusion + paleta oscura + hoja de estilos (llamar una vez al arrancar)."""
    global _guard
    from PySide6.QtGui import QColor, QPalette
    if _guard is None:
        _guard = _make_guard()
        app.installEventFilter(_guard)
    load_fonts()
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in ((QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, SURFACE_2),
                        (QPalette.AlternateBase, SURFACE), (QPalette.Text, TEXT),
                        (QPalette.Button, SURFACE_2), (QPalette.ButtonText, TEXT),
                        (QPalette.ToolTipBase, SURFACE_3), (QPalette.ToolTipText, TEXT),
                        (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, ON_ACCENT),
                        (QPalette.PlaceholderText, FAINT), (QPalette.Link, BLUE)):
        pal.setColor(role, QColor(color))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(FAINT))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet())


def dark_title_bar(widget):
    """Barra de título oscura en Windows 10/11 (no hace nada en otros sistemas)."""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = int(widget.winId())
        on = ctypes.c_int(1)
        for attr in (20, 19):          # DWMWA_USE_IMMERSIVE_DARK_MODE (20; 19 en Win10 antiguos)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on),
                                                          ctypes.sizeof(on)) == 0:
                break
    except Exception:
        pass
