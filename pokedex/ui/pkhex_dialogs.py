"""Ventanas para aplicar a la partida lo que sale en la ruleta (con PKHeX.Core).

- `run_async` ejecuta PokeBridge en otro hilo para que la ventana no se congele.
- `ApplyDialog` enseña lo necesario según la opción: lista de Pokémon del juego (con su
  nivel), objetos de una categoría, Pokémon del equipo y estadística, naturaleza, caja...
  y devuelve la acción para PokeBridge. No toca nada: eso lo hace quien la abre.
- `confirm_penalty` pregunta dos veces antes de un castigo (la segunda con «¿Seguro que…?»).
"""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QObject, QRect, QSize, Qt, QThread, Signal, Slot
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSpinBox, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from .. import pkhex
from ..catalog import ROMAN
from . import icons, theme
from .sprites import SpriteCache, placeholder, sprite_or_placeholder
from .widgets import Callout, button, label

EGG_SPRITE_NAME = "Huevo"
LEGEND_TAGS = {1: "Legendario", 2: "Legendario", 3: "Singular"}
# Naturalezas: la n sube la estadística n // 5 y baja la n % 5 (Atq, Def, Vel, AtE, DfE)
NATURE_STATS = ["Atq", "Def", "Vel", "AtE", "DfE"]
# Orden de las estadísticas en PKHeX: PS, Ataque, Defensa, Velocidad, At. Esp., Def. Esp.
STAT_ORDER = [0, 1, 2, 4, 5, 3]          # orden para enseñarlas (PS, Atq, Def, AtE, DfE, Vel)


def fold(text: str) -> str:
    """Minúsculas y sin tildes, para buscar."""
    t = unicodedata.normalize("NFD", text or "")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


def nature_label(names: list[str], n: int) -> str:
    up, down = divmod(n, 5)
    if up == down:
        return f"{names[n]}, neutra"
    return f"{names[n]}  (+{NATURE_STATS[up]}  −{NATURE_STATS[down]})"


def hidpi(pix: QPixmap, size: int) -> QPixmap:
    out = pix.scaled(QSize(size * 2, size * 2), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out.setDevicePixelRatio(2.0)
    return out


def mon_sprite(mon: dict, size: int) -> QPixmap:
    if mon.get("egg"):
        return hidpi(egg_pixmap(), size)
    pix = sprite_or_placeholder(mon.get("species", 0), mon.get("shiny", False),
                                mon.get("species_name", "?"), 96)
    return hidpi(pix, size)


def egg_pixmap(size: int = 96) -> QPixmap:
    """Huevo dibujado (sin depender de internet)."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.EGG))
    p.drawEllipse(QRect(int(size * .22), int(size * .1), int(size * .56), int(size * .78)))
    p.setBrush(QColor(theme.EGG_SPOT))
    for x, y, r in ((.38, .3, .12), (.58, .52, .1), (.4, .66, .08)):
        p.drawEllipse(QRect(int(size * x), int(size * y), int(size * r), int(size * r)))
    p.end()
    return pix


# --- hilo para PokeBridge ---------------------------------------------------------------------
class _Worker(QThread):
    ok = Signal(object)
    fail = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.ok.emit(self.fn())
        except pkhex.PKHeXError as e:
            self.fail.emit(str(e))
        except Exception as e:  # noqa: BLE001 - se enseña al usuario
            self.fail.emit(f"Error inesperado: {e}")


class _Relay(QObject):
    """Vive en el hilo de la ventana: así las respuestas del hilo se atienden en él."""

    def __init__(self, on_ok, on_fail, parent):
        super().__init__(parent)
        self.on_ok = on_ok
        self.on_fail = on_fail

    @Slot(object)
    def ok(self, value):
        self.on_ok(value)

    @Slot(str)
    def fail(self, message):
        self.on_fail(message)


def run_async(owner: QWidget, fn, on_ok, on_fail):
    """Ejecuta `fn` en otro hilo y llama a on_ok / on_fail en el hilo de la ventana."""
    relay = _Relay(on_ok, on_fail, owner)
    w = _Worker(fn)
    keep = owner.__dict__.setdefault("_pk_workers", [])
    keep.append((w, relay))
    w.ok.connect(relay.ok)
    w.fail.connect(relay.fail)

    def done():
        if (w, relay) in keep:
            keep.remove((w, relay))
        relay.deleteLater()
        w.deleteLater()
    w.finished.connect(relay.deleteLater)
    w.finished.connect(done)
    w.start()
    return w


# --- confirmaciones ---------------------------------------------------------------------------
def confirm_penalty(parent: QWidget, what: str, game_title: str) -> bool:
    box = QMessageBox(QMessageBox.Question, "Aplicar castigo",
                      f"¿Quieres aplicar el castigo a tu partida de {game_title}?\n\n{what}",
                      QMessageBox.Yes | QMessageBox.No, parent)
    box.button(QMessageBox.Yes).setText("Sí, aplicar")
    box.button(QMessageBox.No).setText("No")
    box.setDefaultButton(QMessageBox.No)
    theme.danger_box(box, box.button(QMessageBox.Yes))
    if box.exec() != QMessageBox.Yes:
        return False
    box = QMessageBox(QMessageBox.Warning, "¿Seguro?",
                      f"¿Seguro que quieres aplicarlo?\n\n{what}\n\n"
                      "Se guarda una copia de la partida antes, por si acaso.",
                      QMessageBox.Yes | QMessageBox.No, parent)
    box.button(QMessageBox.Yes).setText("Sí, seguro")
    box.button(QMessageBox.No).setText("Mejor no")
    box.setDefaultButton(QMessageBox.No)
    theme.danger_box(box, box.button(QMessageBox.Yes))
    return box.exec() == QMessageBox.Yes


# --- listas con sprite ------------------------------------------------------------------------
ROLE_DEX = Qt.UserRole + 1
ROLE_SUB = Qt.UserRole + 2
ROLE_TAG = Qt.UserRole + 3
ROLE_SHINY = Qt.UserRole + 4
ROLE_EGG = Qt.UserRole + 5
ROLE_CHECK = Qt.UserRole + 6


class SpriteRowDelegate(QStyledItemDelegate):
    """Fila con sprite (se pide solo al pintarse: así no se descargan todos), nombre,
    texto pequeño y etiqueta a la derecha."""
    H = 50

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.H)

    def paint(self, p: QPainter, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = option.rect
        selected = option.state & QStyle.State_Selected
        if selected or option.state & QStyle.State_MouseOver:
            p.fillRect(r, QColor(theme.SURFACE_4 if selected else theme.SURFACE_2))
            if selected:
                p.fillRect(QRect(r.left(), r.top(), 4, r.height()), QColor(theme.ACCENT))
        dex = index.data(ROLE_DEX)
        name = index.data(Qt.DisplayRole) or ""
        x = r.left() + (12 if dex is not None else 14)
        if dex is not None:
            if index.data(ROLE_EGG):
                pix = egg_pixmap()
            else:
                pix = SpriteCache.get().pixmap(int(dex), bool(index.data(ROLE_SHINY)))
                if pix is None:
                    pix = placeholder(name, 36)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRect(x, r.top() + (r.height() - 36) // 2, 36, 36), pix)
            x += 46
        tag = index.data(ROLE_TAG) or ""
        tag_w = 0
        if tag:
            p.setFont(theme.text_font(13, 600))
            tag_w = p.fontMetrics().horizontalAdvance(tag) + 14
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRect(r.right() - tag_w, r.top(), tag_w - 8, r.height()),
                       Qt.AlignRight | Qt.AlignVCenter, tag)
        if index.data(ROLE_CHECK):                       # hecho: tic verde a la derecha
            tick = icons.pixmap("check", theme.GREEN, 16)
            p.drawPixmap(QRect(r.right() - 24, r.top() + (r.height() - 16) // 2, 16, 16), tick)
            tag_w = 28
        sub = index.data(ROLE_SUB) or ""
        p.setFont(theme.text_font(14, 600 if sub else 400))
        text_r = QRect(x, r.top(), r.right() - x - tag_w - 8, r.height())
        if sub:
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRect(x, r.top() + 6, text_r.width(), 20), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(name, Qt.ElideRight, text_r.width()))
            p.setFont(theme.text_font(13))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRect(x, r.top() + 26, text_r.width(), 17), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(sub, Qt.ElideRight, text_r.width()))
        else:
            p.setPen(QColor(theme.TEXT))
            p.drawText(text_r, Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(name, Qt.ElideRight, text_r.width()))
        p.restore()


class SearchList(QWidget):
    """Buscador + lista. Cada entrada: (texto, sub, datos, dex|None, etiqueta)."""
    picked = Signal(object)
    activated = Signal(object)

    def __init__(self, placeholder_text: str, sprites: bool, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText(placeholder_text)
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.FAINT), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setItemDelegate(SpriteRowDelegate(self.list))
        self.list.currentItemChanged.connect(
            lambda cur, _p: self.picked.emit(cur.data(Qt.UserRole) if cur else None))
        self.list.itemDoubleClicked.connect(lambda it: self.activated.emit(it.data(Qt.UserRole)))
        lay.addWidget(self.list, 1)
        self.empty = label("Nada coincide con la búsqueda.", "muted")
        self.empty.hide()
        lay.addWidget(self.empty)
        if sprites:
            SpriteCache.get().loaded.connect(lambda _k: self.list.viewport().update())

    def set_entries(self, entries: list[tuple]):
        self.list.clear()
        for text, sub, data, dex, tag, *extra in entries:
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, data)
            it.setData(ROLE_SUB, sub)
            it.setData(ROLE_DEX, dex)
            it.setData(ROLE_TAG, tag)
            if extra:
                it.setData(ROLE_SHINY, extra[0].get("shiny", False))
                it.setData(ROLE_EGG, extra[0].get("egg", False))
            it.setData(Qt.UserRole + 10, fold(f"{text} {sub}"))
            self.list.addItem(it)
        self._filter(self.search.text())

    def _filter(self, text: str):
        needle = fold(text.strip())
        first = None
        shown = 0
        for i in range(self.list.count()):
            it = self.list.item(i)
            hide = bool(needle) and needle not in it.data(Qt.UserRole + 10)
            it.setHidden(hide)
            if not hide:
                shown += 1
                first = first or it
        self.empty.setVisible(shown == 0)
        cur = self.list.currentItem()
        if (cur is None or cur.isHidden()) and first is not None:
            self.list.setCurrentItem(first)
        elif shown == 0:
            self.list.setCurrentItem(None)

    def current(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it and not it.isHidden() else None


class PartyPicker(QWidget):
    """Tarjetas con el equipo; se elige una."""
    changed = Signal(object)

    def __init__(self, party: list[dict], extra=None, enabled=None, parent=None):
        super().__init__(parent)
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.mons: dict[int, dict] = {}
        self.cards: dict[int, QPushButton] = {}
        first = None
        for i, mon in enumerate(party):
            ok = (enabled(mon) if enabled else True) and not mon.get("egg")
            btn = QPushButton()
            btn.setObjectName("PartyCard")
            btn.setCheckable(True)
            btn.setEnabled(ok)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(70)
            bl = QHBoxLayout(btn)
            bl.setContentsMargins(10, 8, 10, 8)
            bl.setSpacing(10)
            sp = QLabel()
            sp.setFixedSize(48, 48)
            sp.setAttribute(Qt.WA_TransparentForMouseEvents)
            sp.setPixmap(mon_sprite(mon, 48))
            tx = QVBoxLayout()
            tx.setSpacing(1)
            name = mon.get("name") or mon.get("species_name")
            t1 = label(f"{name}", "h3")
            t2 = label(f"{mon.get('species_name')}, nv. {mon.get('level')}", "caption")
            t3 = label(extra(mon) if extra else "", "faint")
            for w in (t1, t2, t3):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
                tx.addWidget(w)
            t3.setVisible(bool(t3.text()))
            bl.addWidget(sp)
            bl.addLayout(tx, 1)
            slot = mon["slot"]
            self.mons[slot] = mon
            self.cards[slot] = btn
            self.group.addButton(btn, slot)
            lay.addWidget(btn, i // 2, i % 2)
            if ok and first is None:
                first = btn
        self.group.idToggled.connect(lambda sid, on: on and self.changed.emit(self.mons[sid]))
        if first:
            first.setChecked(True)
        self.sprites = {slot: c.findChild(QLabel) for slot, c in self.cards.items()}
        SpriteCache.get().loaded.connect(self._refresh_sprites)

    def _refresh_sprites(self, _k):
        for slot, lab in self.sprites.items():
            if lab is not None:
                lab.setPixmap(mon_sprite(self.mons[slot], 48))

    def current(self) -> dict | None:
        sid = self.group.checkedId()
        return self.mons.get(sid) if sid >= 0 else None


class StatPicker(QWidget):
    """Botones con las estadísticas y su valor actual."""

    def __init__(self, info: dict, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind               # "ivs" | "evs"
        self.gen = info.get("generation", 0)
        self.max = info.get("max_iv" if kind == "ivs" else "max_ev", 31)
        self.names = info.get("stats") or ["PS", "Ataque", "Defensa", "Velocidad",
                                           "Ataque Especial", "Defensa Especial"]
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.group = QButtonGroup(self)
        order = [0, 1, 2, 4, 3] if self.gen <= 2 else STAT_ORDER
        self.buttons: dict[int, QPushButton] = {}
        for i, stat in enumerate(order):
            btn = QPushButton()
            btn.setObjectName("StatCard")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(46)
            self.group.addButton(btn, stat)
            self.buttons[stat] = btn
            lay.addWidget(btn, i // 3, i % 3)
        self.mon: dict | None = None

    def stat_name(self, stat: int) -> str:
        if self.gen <= 2 and stat == 4:
            return "Especial"
        return self.names[stat]

    def set_mon(self, mon: dict | None):
        self.mon = mon
        values = (mon or {}).get(self.kind, [0] * 6)
        total = (mon or {}).get("ev_total", 0)
        for stat, btn in self.buttons.items():
            v = values[stat] if stat < len(values) else 0
            full = v >= self.max
            if self.kind == "evs" and self.gen >= 3 and not full:
                full = total >= 510
            btn.setText(f"{self.stat_name(stat)}\n{v} / {self.max}")
            btn.setEnabled(mon is not None and not (full and v >= self.max))
            if self.kind == "evs" and self.gen >= 3 and total >= 510 and v < self.max:
                btn.setEnabled(False)
                btn.setToolTip("Ya tiene 510 EVs en total")
            else:
                btn.setToolTip("")
        cur = self.group.checkedButton()
        if cur is None or not cur.isEnabled():
            for btn in self.buttons.values():
                if btn.isEnabled():
                    btn.setChecked(True)
                    break

    def current(self) -> int | None:
        sid = self.group.checkedId()
        return sid if sid >= 0 and self.group.checkedButton().isEnabled() else None


# --- el diálogo -------------------------------------------------------------------------------

class ApplyDialog(QDialog):
    """Elige lo que haga falta y devuelve `self.action` para PokeBridge."""

    def __init__(self, option, action: str, game, info: dict, parent=None):
        super().__init__(parent)
        self.option = option
        self.kind = action
        self.game = game
        self.info = info
        self.action: dict | None = None
        self.summary = ""                     # texto para la confirmación de castigos
        self.setWindowTitle(f"Aplicar: {option.name}")
        theme.dark_title_bar(self)
        self.setProperty("wedge", 112)
        self.setProperty("tone", theme.DANGER if action in pkhex.PENALTIES else theme.GREEN)
        self.setMinimumWidth(560)
        self.feat = info.get("features", {})
        self.cat = info.get("catalog", {})
        self.party = [m for m in info.get("party", []) if not m.get("egg")]

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(38)
        sp = QLabel()
        sp.setFixedSize(60, 60)
        sp.setPixmap(hidpi(sprite_or_placeholder(option.pokemon, option.shiny,
                                                 option.pokemon_name or option.name, 96), 60))
        head.addWidget(sp)
        tx = QVBoxLayout()
        tx.setSpacing(2)
        is_penalty = action in pkhex.PENALTIES
        tx.addWidget(label("Castigo" if is_penalty else "Premio", "eyebrow"))
        tx.addWidget(label(option.name, "h1"))
        gen = info.get("generation")
        trainer = info.get("trainer") or "?"
        tx.addWidget(label(f"{game.title}, partida de {trainer}"
                           + (f" (gen. {ROMAN[gen]})" if gen else ""), "muted"))
        head.addLayout(tx, 1)
        root.addLayout(head)
        root.addSpacing(8)

        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        root.addLayout(self.body, 1)

        self.note = Callout("info", "Antes de cambiar nada se guarda una copia de la partida "
                                    "(la puedes restaurar en Biblioteca, en «Ver copias»).")
        root.addWidget(self.note)
        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = button("Cancelar")
        cancel.clicked.connect(self.reject)
        self.ok_btn = button("Aplicar", "check", "danger" if is_penalty else "primary")
        self.ok_btn.clicked.connect(self._accept)
        self.ok_btn.setDefault(True)
        foot.addWidget(cancel)
        foot.addWidget(self.ok_btn)
        root.addLayout(foot)
        self.collect = lambda: None
        self._build()

    # --- construcción según la acción ---------------------------------------------------------
    def _build(self):
        k = self.kind
        if k.startswith("item:"):
            cat = k.split(":", 1)[1]
            if cat == "menta":
                return self._build_menta()
            return self._build_items(cat)
        if k == "fixed:shiny_charm":
            return self._build_fixed_item(self.feat.get("shiny_charm"), "Amuleto Iris",
                                          "Se añade el Amuleto Iris a tus objetos clave.")
        if k == "fixed:rare_candy":
            return self._build_fixed_item(self.feat.get("rare_candy"), "Caramelo raro",
                                          "Se añade un Caramelo raro a la mochila.", count=True)
        if k in ("pokemon", "legendario"):
            return self._build_species(legendary=(k == "legendario"))
        if k == "huevo":
            return self._build_egg()
        if k in ("evs", "ivs"):
            return self._build_stats(k)
        if k in ("parche", "capsula"):
            return self._build_ability(hidden=(k == "parche"))
        if k == "menta":
            return self._build_menta()
        if k == "p_objeto":
            return self._build_lose_item()
        if k == "p_pc":
            return self._build_party_to_box()
        if k == "p_dinero":
            return self._build_money()
        if k == "p_liberar":
            return self._build_release()

    def _items(self, key: str) -> list[dict]:
        return self.cat.get(key, [])

    def _build_items(self, key: str, intro: str | None = None):
        items = self._items(key)
        titles = {"competitivo": "Elige el objeto competitivo", "evolutivo": "Elige el objeto evolutivo",
                  "baya": "Elige la baya", "mt": "Elige la MT", "menta": "Elige la menta"}
        self.body.addWidget(label(intro or titles.get(key, "Elige el objeto"), "h3"))
        lst = SearchList("Buscar…", sprites=False)
        lst.set_entries([(it["n"], "", it["id"], None, "") for it in items])
        lst.setMinimumHeight(330)
        lst.activated.connect(lambda _d: self._accept())
        self.body.addWidget(lst, 1)
        count = QSpinBox()
        count.setRange(1, 99)
        count.setValue(1)
        count.setFixedWidth(90)
        if key not in ("mt",):
            row = QHBoxLayout()
            row.addWidget(label("Cantidad", "muted"))
            row.addWidget(count)
            row.addStretch(1)
            self.body.addLayout(row)
        self.ok_btn.setText("Añadir a la mochila")
        self.resize(560, 620)
        lst.search.setFocus()

        def collect():
            item = lst.current()
            if item is None:
                return None
            return {"op": "give_item", "item": item, "count": count.value() if key != "mt" else 1}
        self.collect = collect

    def _build_fixed_item(self, item_id: int, name: str, text: str, count: bool = False):
        self.body.addWidget(label(text, wrap=True))
        spin = QSpinBox()
        spin.setRange(1, 99)
        spin.setValue(1)
        spin.setFixedWidth(90)
        if count:
            row = QHBoxLayout()
            row.addWidget(label("Cantidad", "muted"))
            row.addWidget(spin)
            row.addStretch(1)
            self.body.addLayout(row)
        self.ok_btn.setText("Añadir a la mochila")
        self.collect = lambda: {"op": "give_item", "item": item_id, "count": spin.value()}

    def _level_default(self) -> int:
        levels = [m.get("level", 5) for m in self.party]
        return max(levels) if levels else 5

    def _build_species(self, legendary: bool):
        species = self.cat.get("species", [])
        if legendary:
            pool = [s for s in species if s.get("l")]
            title = "Elige el legendario"
        else:
            pool = [s for s in species if not s.get("l")]
            title = "Elige el Pokémon"
        self.body.addWidget(label(title, "h3"))
        self.body.addWidget(label(f"{len(pool)} Pokémon de este juego, por número de la Pokédex "
                                  "Nacional. Va a la caja del PC.", "caption", wrap=True))
        lst = SearchList("Buscar por nombre o número…", sprites=True)
        lst.set_entries([(s["n"], f"Nº {s['id']:04d}", s, s["id"], LEGEND_TAGS.get(s.get("l"), ""))
                         for s in pool])
        lst.setMinimumHeight(360)
        lst.activated.connect(lambda _d: self._accept())
        self.body.addWidget(lst, 1)
        row = QHBoxLayout()
        row.addWidget(label("Nivel", "muted"))
        lvl = QSpinBox()
        lvl.setRange(1, 100)
        lvl.setValue(self._level_default())
        lvl.setFixedWidth(90)
        row.addWidget(lvl)
        row.addWidget(label("Por defecto, el nivel más alto de tu equipo.", "faint"))
        row.addStretch(1)
        self.body.addLayout(row)
        self.ok_btn.setText("Enviar a la caja")
        self.resize(580, 680)
        lst.search.setFocus()

        def collect():
            s = lst.current()
            if s is None:
                return None
            self.summary = f"{s['n']} (nivel {lvl.value()})"
            return {"op": "add_pokemon", "species": s["id"], "form": s.get("f", 0),
                    "level": lvl.value()}
        self.collect = collect

    def _build_egg(self):
        self.body.addWidget(label("Se manda a la caja un huevo de un Pokémon al azar de este juego "
                                  "(sin legendarios). Sácalo al equipo y camina para que eclosione.",
                                  wrap=True))
        self.body.addWidget(label("La especie se sabe al aplicarlo.", "caption"))
        self.ok_btn.setText("Enviar huevo a la caja")
        self.collect = lambda: {"op": "add_egg"}

    def _party_section(self, title: str, extra=None, enabled=None) -> PartyPicker:
        self.body.addWidget(label(title, "h3"))
        picker = PartyPicker(self.party, extra, enabled)
        self.body.addWidget(picker)
        return picker

    def _build_stats(self, kind: str):
        word = "IVs" if kind == "ivs" else "EVs"
        picker = self._party_section("Pokémon del equipo")
        self.body.addWidget(label(f"Estadística ({word} al máximo)", "h3"))
        stats = StatPicker(self.info, kind)
        self.body.addWidget(stats)
        if kind == "evs" and self.info.get("generation", 0) >= 3:
            self.body.addWidget(label("Máximo 252 por estadística y 510 en total: si no caben "
                                      "todos, se sube lo que quepa.", "caption", wrap=True))
        picker.changed.connect(stats.set_mon)
        stats.set_mon(picker.current())
        self.ok_btn.setText("Subir al máximo")

        def collect():
            mon, stat = picker.current(), stats.current()
            if mon is None or stat is None:
                return None
            return {"op": "max_iv" if kind == "ivs" else "max_ev", "slot": mon["slot"], "stat": stat}
        self.collect = collect

    def _build_ability(self, hidden: bool):
        item = self.feat.get("patch_item" if hidden else "capsule_item")
        name = "Parche Habilidad" if hidden else "Cápsula Habilidad"
        if item:
            return self._build_fixed_item(item, name, f"Se añade un {name} a la mochila: úsalo en "
                                                      "el Pokémon que quieras.")

        gen = self.info.get("generation", 0)

        def target(mon):
            return pkhex.ability_target(mon, hidden, gen)

        def extra(mon):
            t = target(mon)
            if t:
                return f"{mon.get('ability_name')} → {t}"
            if pkhex.pid_locked(mon, gen):
                return "Variocolor: perdería el brillo"
            return f"{mon.get('ability_name')} (no cambia)"
        self.body.addWidget(label("Este juego no tiene ese objeto: se cambia directamente la "
                                  "habilidad del Pokémon que elijas.", "muted", wrap=True))
        picker = self._party_section("Pokémon del equipo", extra, lambda m: target(m) is not None)
        self.ok_btn.setText("Cambiar habilidad")

        def collect():
            mon = picker.current()
            if mon is None:
                return None
            return {"op": "hidden_ability" if hidden else "swap_ability", "slot": mon["slot"]}
        self.collect = collect

    def _build_menta(self):
        if self.feat.get("mint_items") and self.cat.get("menta"):
            return self._build_items("menta")
        names = self.info.get("natures_list") or []
        self.body.addWidget(label("Este juego no tiene mentas: se cambia directamente la "
                                  "naturaleza del Pokémon que elijas.", "muted", wrap=True))
        gen = self.info.get("generation", 0)
        picker = self._party_section(
            "Pokémon del equipo",
            lambda m: ("Variocolor: perdería el brillo" if pkhex.pid_locked(m, gen, "nature")
                       else f"Naturaleza: {m.get('nature_name')}"),
            lambda m: not pkhex.pid_locked(m, gen, "nature"))
        self.body.addWidget(label("Nueva naturaleza", "h3"))
        combo = QComboBox()
        for n in range(len(names)):
            combo.addItem(nature_label(names, n), n)
        self.body.addWidget(combo)
        if self.info.get("generation") in (3, 4):
            self.body.addWidget(label("En la 3.ª y 4.ª generación la naturaleza sale del «PID» del "
                                      "Pokémon: se le genera uno nuevo con el mismo sexo y "
                                      "habilidad.", "caption", wrap=True))
        picker.changed.connect(lambda m: m and combo.setCurrentIndex(max(0, m.get("nature", 0))))
        if picker.current():
            combo.setCurrentIndex(max(0, picker.current().get("nature", 0)))
        self.ok_btn.setText("Cambiar naturaleza")

        def collect():
            mon = picker.current()
            if mon is None:
                return None
            return {"op": "set_nature", "slot": mon["slot"], "nature": combo.currentData()}
        self.collect = collect

    # castigos
    def _build_lose_item(self):
        self.body.addWidget(label("El ganador elige a qué Pokémon le quitas el objeto equipado. "
                                  "El objeto se pierde.", "muted", wrap=True))
        picker = self._party_section(
            "Pokémon del equipo",
            lambda m: f"Lleva: {m.get('held_item_name')}" if m.get("held_item") else "No lleva objeto",
            lambda m: bool(m.get("held_item")))
        self.ok_btn.setText("Quitar objeto")

        def collect():
            mon = picker.current()
            if mon is None:
                return None
            self.summary = f"{mon.get('name')} pierde {mon.get('held_item_name')}."
            return {"op": "remove_held_item", "slot": mon["slot"]}
        self.collect = collect

    def _build_party_to_box(self):
        self.body.addWidget(label("El ganador elige qué Pokémon de tu equipo va a la caja del PC.",
                                  "muted", wrap=True))
        picker = self._party_section("Pokémon del equipo")
        self.ok_btn.setText("Mandar a la caja")

        def collect():
            mon = picker.current()
            if mon is None:
                return None
            self.summary = f"{mon.get('name')} se va a la caja del PC."
            return {"op": "party_to_box", "slot": mon["slot"]}
        self.collect = collect

    def _build_money(self):
        money = int(self.info.get("money", 0))
        self.body.addWidget(label(f"Tienes {money:,} ₽. Pierdes la mitad: te quedas con "
                                  f"{money // 2:,} ₽.".replace(",", "."), wrap=True))
        self.ok_btn.setText("Perder la mitad")
        self.summary = f"Tu dinero baja de {money:,} ₽ a {money // 2:,} ₽.".replace(",", ".")
        self.collect = lambda: {"op": "half_money"}

    def _build_release(self):
        boxed = self.info.get("boxed", [])
        self.body.addWidget(label("El ganador elige qué Pokémon de tus cajas liberas. "
                                  "Desaparece de la partida.", "muted", wrap=True))
        lst = SearchList("Buscar en las cajas…", sprites=True)
        entries = []
        for b in boxed:
            name = b.get("name") or b.get("species_name")
            sub = (f"{b.get('species_name')}, nv. {b.get('level')}. "
                   f"{b.get('box_name')}, hueco {b.get('slot', 0) + 1}")
            if b.get("egg"):
                sub = f"Huevo. {b.get('box_name')}, hueco {b.get('slot', 0) + 1}"
            entries.append((name, sub, b, b.get("species"), "", b))
        lst.set_entries(entries)
        lst.setMinimumHeight(340)
        self.body.addWidget(lst, 1)
        self.ok_btn.setText("Liberar")
        self.resize(560, 620)

        def collect():
            b = lst.current()
            if b is None:
                return None
            self.summary = f"Liberas a {b.get('name')} ({b.get('box_name')})."
            return {"op": "release_box", "box": b["box"], "slot": b["slot"]}
        self.collect = collect

    def _accept(self):
        action = self.collect()
        if action is None:
            QMessageBox.information(self, "Falta elegir", "Elige primero una opción de la lista.")
            return
        self.action = action
        self.accept()
