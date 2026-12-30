"""Pestaña «Combate online»: 3DS (salas de Azahar) y Switch (Ryujinx).

En Switch no hace falta Radmin: Ryujinx trae su multijugador por Internet y basta con que los
dos tengan la misma clave, que va en la invitación.

Todo lo posible es automático:
- En 3DS, quien crea la sala elige: conexión automática (bridge.py, sin router ni permisos) o Radmin
  VPN, que se descarga e instala desde aquí. Quien se une no elige: va en la invitación.
- Nunca se cambia de una a otra por su cuenta: si falla, sale una guía (online_guide.py).
- En «Opciones de la sala» también se puede abrir el puerto en el router mientras se juega (upnp.py).
- Firewall: con Radmin o el router, la primera vez se ponen las reglas (con el aviso de Windows).
- Azahar: se le pone tu nombre de consola, la sala y un atajo, y se conecta solo.
- Antes de abrir Azahar, el invitado comprueba que llega al PC del anfitrión.
"""
from __future__ import annotations

import html
import re
import secrets
import sys

from PySide6.QtCore import (Property, QEasingCurve, QEvent, QPointF, QProcess, QPropertyAnimation, Qt,
                            QTimer, QUrl, Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QPainter, QPen, QPixmap, QPolygonF,
                           QRadialGradient)
from PySide6.QtNetwork import QHostAddress, QTcpServer
from PySide6.QtWidgets import (QApplication, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea, QSizePolicy,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .. import logs, netsetup, online, online_guide, procs, switch, upnp
from ..bridge import Bridge
from ..config import DATA_DIR, Config
from ..romscan import Game
from . import icons, theme
from .connection_dialog import ConnectionDialog
from .online_guide import OnlineGuideDialog
from .pkhex_dialogs import run_async
from .widgets import (Callout, Collapsible, Combo, LinkButton, StatusDot, button, card, cover_pixmap,
                      icon_button, label, repolish, short_title, subtitle)

# Dónde se combate dentro de cada juego (la franja de abajo)
TIPS = [("6", "X, Y y ROZA", "PSS, en Transeúntes"),
        ("7", "Sol, Luna y Ultra", "Festi Plaza"),
        ("8", "Espada y Escudo", "Botón Y, con el mismo código")]
IN_GAME = {
    "sword": "En el juego: pulsa <b>Y</b> (Y-Comm), <b>sin conectarte a Internet</b>, elige combatir "
             "o intercambiar y poned los dos el mismo código.",
    "": "En el juego, usad el menú de <b>juego local</b> (comunicación inalámbrica), no el de Internet.",
}
IN_GAME["shield"] = IN_GAME["sword"]


def where_3ds(g: Game | None) -> str:
    """Dónde se encuentra al otro en ese juego de 3DS."""
    if g and g.gen == 7:
        return " En el juego: Festi Plaza, y elige <b>juego local</b>, no Internet."
    return " En el juego: PSS › Transeúntes (no hace falta el botón de Internet)."


# «[  12.3] Network <Info> network\\room.cpp:…: [127.0.0.1] JUGADOR has joined.»
JOIN_RE = re.compile(r"\] ([^\[\]]+?) has (joined|left|been kicked|been banned)\.?\s*$")
CONNECT_RESULT = {
    "ok": ("ok", "Azahar está conectado a la sala."),
    "dialog": ("warn", "Falta un paso. En la ventana <b>Conectar a sala</b> de Azahar, pon la "
                       "contraseña y pulsa <b>Conectar</b>."),
    "manual": ("warn", "Falta un paso. En Azahar: <b>Multijugador › Conectar a sala</b>, pon la "
                       "contraseña y pulsa <b>Conectar</b>. Lo demás ya está puesto."),
    "running": ("warn", "Azahar ya estaba abierto, así que no ha leído la sala nueva. Ciérralo "
                        "(guarda antes) y vuelve a pulsar el botón, o en Azahar: <b>Multijugador › "
                        "Conectar a sala</b>, escribe la IP {ip} y el puerto {port}, y <b>Conectar</b>."),
}


def by_hand(result: str, password: str) -> str:
    """Lo que hace falta para acabar a mano: la contraseña a la vista y volver a probar solo."""
    text = (f"<br>Contraseña: <b>{html.escape(password)}</b> · <a href='copy'>Copiar</a>"
            if password and result != "ok" else "")
    if result in ("dialog", "manual", "error"):
        text += "<br><a href='again'>Que lo intente otra vez el launcher</a>"
    return text


class Arm(QWidget):
    """Un brazo de la V: título, contenido, lo que pasará al pulsar y, abajo, la acción.

    El borde de dentro es diagonal, así que cada parte mide lo que cabe a su altura."""
    TOP, ACTION, AIR = 24, 54, 34

    def __init__(self, title: str, action: QWidget, mirror: bool = False, parent=None):
        super().__init__(parent)
        self.mirror = mirror
        self.title = label(title, "h1")
        self.title.setParent(self)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(12)
        self.scroll.setWidget(body)
        self.foot_box = QWidget(self)
        self.foot = QVBoxLayout(self.foot_box)
        self.foot.setContentsMargins(0, 0, 0, 0)
        self.foot.setSpacing(10)
        self.action = action
        action.setParent(self)

    def _room(self, y: float) -> int:
        """Ancho libre para el contenido a esa altura."""
        return int(self.width() - (self.height() - y) * theme.CUT - theme.PAD - self.AIR)

    def event(self, e):
        if e.type() == QEvent.LayoutRequest:         # ha cambiado algo de dentro
            self.place()
        return super().event(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.place()

    def place(self):
        w0, h = self._room(self.TOP + 40), self.height()
        if w0 < 60:
            return
        x = self.width() - theme.PAD - w0 if self.mirror else theme.PAD
        self.title.setGeometry(x, self.TOP, w0 + 20, 32)
        y_action = h - 24 - self.ACTION
        # El pie: más ancho cuanto más abajo está (en el brazo izquierdo)
        w = w0
        tall = 0
        for _ in range(2):
            tall = max(self.foot.heightForWidth(w), 0) if self.foot.hasHeightForWidth() \
                else self.foot.sizeHint().height()
            if not self.mirror:
                w = self._room(y_action - 18 - tall)
        self.foot_box.setGeometry(x, y_action - 18 - tall, w, tall)
        # Lo de dentro nunca es más ancho que el brazo: si un texto no cabe, no corta todo lo demás
        self.scroll.widget().setMaximumWidth(w0 + 10)
        top = self.TOP + 32 + 16
        self.scroll.setGeometry(x, top, w0 + 10, max(40, y_action - 18 - tall - 14 - top))
        self.scroll.widget().layout().setContentsMargins(0, 0, 10, 0)
        aw = self._room(y_action) + self.AIR - 26 + int(self.ACTION * theme.CUT)
        self.action.setGeometry(self.width() - theme.PAD - aw if self.mirror else theme.PAD,
                                y_action, aw, self.ACTION)


class Stage(QWidget):
    """Los dos brazos de la V y, en medio, el estado y la llama."""
    GAP, EDGE = 15, 10

    def __init__(self, left: QWidget, right: QWidget, parent=None):
        super().__init__(parent)
        self.left, self.right = left, right
        left.setParent(self)
        right.setParent(self)
        self.title = label("", "display", wrap=True, alignment=Qt.AlignCenter)
        self.sub = label("", "muted", wrap=True, rich=True, alignment=Qt.AlignHCenter | Qt.AlignTop)
        for w in (self.title, self.sub):
            w.setParent(self)
        self._heat = 0.0
        self.anim = QPropertyAnimation(self, b"heat", self)
        self.anim.setDuration(320)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_heat(self) -> float:
        return self._heat

    def _set_heat(self, v: float):
        self._heat = v
        self.update()

    heat = Property(float, _get_heat, _set_heat)       # 0 apagada, 1 encendida

    def light(self, on: bool):
        end = 1.0 if on else 0.0
        if self.anim.endValue() != end:
            self.anim.stop()
            self.anim.setStartValue(self._heat)
            self.anim.setEndValue(end)
            self.anim.start()

    def say(self, title: str, sub: str):
        self.title.setText(title)
        self.sub.setText(sub)
        self._place_center()

    def _inner(self, y: float) -> float:
        return self.width() / 2 - self.GAP - (self.height() - y) * theme.CUT

    def resizeEvent(self, e):
        super().resizeEvent(e)
        arm = int(self.width() / 2 - self.GAP)
        self.left.setGeometry(0, 0, arm, self.height())
        self.right.setGeometry(self.width() - arm, 0, arm, self.height())
        self._place_center()

    def _place_center(self):
        cx = self.width() / 2
        y = 24
        for lab, air, gap in ((self.title, 40, 6), (self.sub, 56, 0)):
            # El hueco se estrecha hacia abajo: se mide por donde acaba el texto
            w = int(2 * (cx - self._inner(y + 60)) - air)
            h = lab.heightForWidth(w)
            lab.setGeometry(int(cx - w / 2), y, w, h)
            lab.raise_()
            y += h + gap

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, cx, t = self.width(), self.height(), self.width() / 2, self._heat
        p.fillRect(self.rect(), QColor(theme.BG))
        size = min(150, h * 0.21)
        base = QPointF(cx, h * 0.68)
        if t > 0:                                    # calor alrededor de la llama
            glow = QRadialGradient(QPointF(cx, base.y() - size / 2), h * 0.5)
            for stop, alpha in ((0, 52), (0.5, 16), (1, 0)):
                c = QColor(theme.LIVE)
                c.setAlpha(int(alpha * t))
                glow.setColorAt(stop, c)
            p.fillRect(self.rect(), glow)
        p.setPen(Qt.NoPen)
        top, low, e = self._inner(0), self._inner(h), self.EDGE
        for flip in (False, True):
            def pt(x, y, flip=flip):
                return QPointF(w - x if flip else x, y)
            p.setBrush(QColor(theme.SURFACE))
            p.drawPolygon(QPolygonF([pt(0, 0), pt(top, 0), pt(low, h), pt(0, h)]))
            p.setBrush(QColor(theme.mix(theme.SURFACE_3, theme.LIVE, t)))
            p.drawPolygon(QPolygonF([pt(top - e, 0), pt(top, 0), pt(low, h), pt(low - e, h)]))
        # La llama del logo: contorno si está apagada, dorada si hay sala
        k = size / 70
        p.translate(base)
        p.scale(k, k)
        p.translate(-128, -126)
        flame = icons.flame_path()
        c = QColor(theme.LIVE)
        c.setAlphaF(t)
        p.setBrush(c)
        p.setPen(QPen(QColor(theme.mix(theme.BORDER_STRONG, theme.LIVE, t)), 2.4 / k))
        p.drawPath(flame)


class OnlinePage(QWidget):
    launch_requested = Signal(object)    # Game (si no hay launch_fn)

    def __init__(self, config: Config, parent=None):
        super().__init__(parent)
        self.config = config
        self.games: list[Game] = []
        self.room: QProcess | None = None
        self.probe_server: QTcpServer | None = None
        self.invite: online.Invite | None = None
        self.players: list[str] = []
        self.host_result = ""           # cómo acabó la entrada de Azahar en tu sala
        self.host_prep: dict = {}
        self.host_again = self.guest_again = None    # vuelve a meter a Azahar en la sala
        self.radmin_opened = False      # ¿abrió el launcher la ventana de Radmin?
        self.my_ip: str | None = None
        self.launch_fn = None           # lo pone la ventana principal: Game -> pid | None
        self.busy = False
        self.mapping: upnp.Mapping | None = None     # puerto abierto en el router
        self.manual: tuple[str, int] | None = None   # (IP pública, puerto) con la regla puesta a mano
        self.host_link: Bridge | None = None         # conexión automática de tu sala
        self.guest_link: Bridge | None = None        # y la de la sala en la que entras
        self.tunnel = ""                # «id@servidor» para la invitación
        self.link_game = ("", False)    # juego que usa guest_link y si ya se ha visto abierto
        self.host_way = "iroh"          # lo que se vuelve a probar desde la guía
        self.asking: ConnectionDialog | None = None
        self.guide: OnlineGuideDialog | None = None
        self.guide_for: tuple[str, str] = ("", "")   # causa y solución por la que ibas
        self.friend_failed = False      # a tu amigo tampoco le deja crear la sala
        self.pending_invite: online.Invite | None = None
        self.switch_invite: online.SwitchInvite | None = None      # la que has pegado

        self.joined: str | None = None  # id del juego con el que has entrado en otra sala

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._build_host()
        self.stage = Stage(self.host_stack, self._build_join())
        outer.addWidget(self.stage, 1)
        outer.addWidget(self._build_strip())
        self._update_stage()

        self.timer = QTimer(self, interval=3000, timeout=self.refresh_network)
        self.timer.start()
        self.renew_timer = QTimer(self, interval=40 * 60 * 1000, timeout=self._renew_port)
        self.refresh_network()
        self._close_leftover_port()

    # --- franja de abajo: dentro del juego y Radmin ---------------------------------------------
    def _build_strip(self) -> QWidget:
        w = card("sink")
        w.setFixedHeight(112)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(theme.PAD, 18, theme.PAD, 14)
        lay.setSpacing(24)

        def column(title: QLabel, sub: QLabel, stretch: int, extra=None):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(title)
            col.addWidget(sub)
            if extra:
                col.addLayout(extra)
            col.addStretch(1)
            lay.addLayout(col, stretch)
        column(label("Dentro del juego", "h2"),
               label("Sin conectaros a Internet desde el juego.", "muted", wrap=True), 5)
        self.tips: dict[str, QLabel] = {}
        for key, title, text in TIPS:
            self.tips[key] = label(title, "h3")
            column(self.tips[key], label(text, "muted", wrap=True), 4)
        self.net_dot = StatusDot()
        self.net_dot.hide()
        self.net_title = label("", "h3")
        self.net_sub = label("", "muted", wrap=True)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.copy_ip_btn = LinkButton("Copiar IP", "Copiar tu IP de Radmin")
        self.copy_ip_btn.clicked.connect(self._copy_ip)
        self.radmin_btn = LinkButton("Abrir Radmin", "Abrir Radmin VPN")
        self.radmin_btn.clicked.connect(self.open_radmin)
        self.install_btn = LinkButton("Instalar", "Descarga el instalador oficial y lo instala")
        self.install_btn.clicked.connect(self.install_radmin)
        for b in (self.copy_ip_btn, self.radmin_btn, self.install_btn):
            row.addWidget(b)
        row.addStretch(1)
        column(self.net_title, self.net_sub, 6, row)
        return w

    def _update_stage(self):
        """El centro de la V cuenta cómo está la cosa."""
        me = netsetup.online_name(self.config)
        others = [p for p in self.players if p != me]
        switch_room = self.room is None and isinstance(self.invite, online.SwitchInvite) \
            and self.host_stack.currentIndex() == 1
        lit = None
        if self.room is not None or switch_room:
            lit = self._game(self.host_game)
            if others:
                names = " y ".join(html.escape(p) for p in others)
                title, sub = "Conectados", (f"{names} {'está' if len(others) == 1 else 'están'} en "
                                            "tu sala.")
            else:
                title = "Sala lista" if switch_room else "Sala abierta"
                sub = "Pásale la invitación a tu amigo."
        elif self.joined:
            lit = next((g for g in self.games if g.id == self.joined), None)
            title, sub = "Estás dentro", "Ya podéis buscaros desde el juego."
        else:
            title = "Combate online"
            sub = ("Uno crea la sala y pasa la invitación. El otro la pega y entra.<br><br>"
                   f"Te verán como <b>{html.escape(me)}</b>.")
        on = title != "Combate online"
        self.stage.say(title, sub)
        self.stage.light(on)
        self.join_btn.set_quiet(self.room is not None or switch_room)
        for key, lab in self.tips.items():
            role = "live" if on and lit and str(lit.gen) == key else "h3"
            if lab.property("role") != role:
                lab.setProperty("role", role)
                repolish(lab)

    def refresh_network(self):
        ips = online.local_ips()
        self.my_ip = online.radmin_ip(ips)
        installed = netsetup.radmin_installed() or sys.platform != "win32"
        if self.my_ip:
            self.net_dot.set_state("ok")
            self.net_title.setText("Radmin VPN, conectado")
            self.net_sub.setText(f"Tu IP: {self.my_ip}")
        elif installed:
            self.net_dot.set_state("idle")
            self.net_title.setText("Radmin VPN, desconectado")
            self.net_sub.setText("De reserva: casi nunca hace falta")
        else:
            self.net_dot.set_state("idle")
            self.net_title.setText("Radmin VPN, sin instalar")
            self.net_sub.setText("De reserva: casi nunca hace falta")
        self.copy_ip_btn.setVisible(bool(self.my_ip))
        self.radmin_btn.setVisible(installed and sys.platform == "win32")
        self.install_btn.setVisible(not installed and not self.busy)
        running = getattr(self.window(), "running", None)
        if self.joined and running is not None and self.joined not in running:
            self.joined = None                       # ha cerrado el juego
        if self.guest_link and running is not None:
            gid, seen = self.link_game
            if gid in running:
                self.link_game = (gid, True)
            elif seen:
                self._drop_guest_link()
        self._update_stage()
        self._update_join_hint()

    def _copy_ip(self):
        QApplication.clipboard().setText(self.my_ip or "")
        self.net_sub.setText(f"Tu IP: {self.my_ip}, copiada")

    def open_radmin(self):
        if not netsetup.radmin_installed():
            self.install_radmin()
            return
        already = netsetup.radmin_running()
        pid = netsetup.open_radmin()
        # Si ya estaba abierto no es «nuestro»: no se cierra al salir con «si_lo_abri»
        if pid and not already:
            self.radmin_opened = True
            if self.config.data.get("radmin_al_salir", "si_lo_abri") != "dejar":
                procs.adopt(pid)

    def install_radmin(self):
        if self.busy:
            return
        res = QMessageBox.question(
            self, "Instalar Radmin VPN",
            "Radmin VPN crea una red privada entre tu PC y el de tu amigo, como si estuvierais "
            "en la misma casa.\n\nSe descarga el instalador oficial (radmin-vpn.com, unos 50 MB), "
            "se comprueba que está firmado por su fabricante y se instala. Windows te pedirá "
            "permiso: pulsa «Sí».\n\n¿Instalarlo ahora?")
        if res != QMessageBox.Yes:
            return
        self.busy = True
        self.install_btn.setEnabled(False)
        self.install_btn.setText("Instalando…")
        self.net_sub.setText("Descargando e instalando Radmin VPN…")
        run_async(self, lambda: netsetup.install_radmin(), self._radmin_installed,
                  lambda msg: self._radmin_installed((False, msg)))

    def _radmin_installed(self, result):
        ok, why = result
        self.busy = False
        self.install_btn.setEnabled(True)
        self.install_btn.setText("Instalar")
        if ok:
            self.open_radmin()
            QMessageBox.information(
                self, "Radmin VPN instalado",
                "Listo. Se ha abierto Radmin VPN:\n\n1. Pulsa el botón redondo para encenderlo "
                "(ON).\n2. Red › Unirse a una red existente, con el nombre y la contraseña que te "
                "pase tu amigo (vienen en su invitación).\n\nEl launcher detecta solo cuándo estás "
                "conectado.")
        elif why == "download":
            QMessageBox.information(self, "Radmin VPN",
                                    "No se pudo descargar automáticamente. Se abre la web oficial: "
                                    "descárgalo, instálalo y vuelve aquí.")
            QDesktopServices.openUrl(QUrl(netsetup.RADMIN_PAGE))
        else:
            QMessageBox.warning(self, "Radmin VPN", why)
        self.refresh_network()

    # --- juegos -------------------------------------------------------------------------------
    def set_games(self, games: list[Game]):
        ryu = switch.ryujinx_exe(self.config) is not None
        self.games = [g for g in games if g.platform == "3ds"
                      or (g.platform == "switch" and g.entry and g.title_id and ryu)]
        for box in (self.host_game, self.join_game):
            keep = box.currentData()
            box.clear()
            for g in self.games:
                text = g.name or g.title + (f", random {str(g.rando.get('seed', '?'))[-6:]}"
                                  if g.randomized else "")
                box.addItem(text, g.id)
            if keep:
                box.setCurrentIndex(max(0, box.findData(keep)))
        none = not self.games
        for w in (self.no_games_host, self.no_games_join):
            w.setVisible(none)
        self.host_btn.setEnabled(not none and self.room is None)
        self.join_btn.setEnabled(not none)
        self._host_mode()

    def _host_mode(self, *_):
        """El formulario enseña lo que toca según la consola del juego elegido."""
        g = self._game(self.host_game)
        sw = bool(g and g.platform == "switch")
        self.host_adv.setVisible(not sw)
        more = not sw and self.host_adv.is_expanded()    # con las opciones abiertas no caben
        self.host_note.setVisible(not sw and bool(self.guide_for[0]))
        self.host_steps.setVisible(not sw and not more and not self.guide_for[0])
        self.host_steps_sw.setVisible(sw)
        self.host_cover.setPixmap(cover_pixmap(g, 112, 112) if g else QPixmap())
        self.host_cover.setVisible(g is not None)
        self.host_sub.setText(subtitle(g) if g else "")

    def _game(self, box: QComboBox) -> Game | None:
        gid = box.currentData()
        return next((g for g in self.games if g.id == gid), None)

    def _no_games_note(self) -> Callout:
        c = Callout("warn", "No tienes juegos de 3DS ni de Switch en la biblioteca. El combate "
                            "online usa los de sexta generación en adelante.")
        c.setVisible(False)
        return c

    @staticmethod
    def _form() -> QFormLayout:
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        return form

    @staticmethod
    def _what_happens(lines: list[str]) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(label("Al pulsar el botón", "eyebrow"))
        for i, text in enumerate(lines, 1):
            row = QHBoxLayout()
            row.setSpacing(10)
            num = label(f"<b>{i}</b>", "muted")
            num.setFixedWidth(12)
            row.addWidget(num, 0, Qt.AlignTop)
            row.addWidget(label(text, wrap=True), 1)
            lay.addLayout(row)
        return box

    def _launch(self, g: Game) -> tuple[int | None, bool]:
        if self.launch_fn:
            return self.launch_fn(g)
        self.launch_requested.emit(g)
        return None, True

    def _connect_azahar(self, launched: tuple[int | None, bool], ip: str, port: int, password: str,
                        on_done):
        """Conecta Azahar a la sala en segundo plano y avisa con on_done(resultado)."""
        pid, fresh = launched
        if not fresh:
            on_done("running")          # ya estaba abierto: no ha leído la sala nueva
            return
        if not pid:
            on_done("manual")
            return
        run_async(self, lambda: netsetup.auto_connect(pid, ip, port, password), on_done,
                  lambda _m: on_done("manual"))

    # --- crear sala ---------------------------------------------------------------------------
    def _build_host(self):
        self.host_stack = QStackedWidget()

        # estado 1: formulario
        self.host_btn = button("Crear sala y jugar", "play", "primary", "lg")
        self.host_btn.side = "fall"
        self.host_btn.clicked.connect(self.start_room)
        setup = Arm("Crear sala", self.host_btn)
        self.no_games_host = self._no_games_note()
        setup.body.addWidget(self.no_games_host)
        self.host_game = Combo()
        self.host_game.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.host_game.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.host_game.setMinimumContentsLength(8)
        self.host_game.currentIndexChanged.connect(self._host_mode)
        self.host_cover = QLabel()
        self.host_sub = label("", "caption", wrap=True)
        pick = QHBoxLayout()
        pick.setSpacing(16)
        pick.addWidget(self.host_cover, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addWidget(label("Tu juego", "eyebrow"))
        col.addWidget(self.host_game)
        col.addWidget(self.host_sub)
        col.addStretch(1)
        pick.addLayout(col, 1)
        setup.body.addLayout(pick)

        adv_w = QWidget()
        adv_form = self._form()
        adv_form.setContentsMargins(0, 0, 0, 0)
        adv_w.setLayout(adv_form)
        self.room_name = QLineEdit(self.config.data.get("online_room_name", "Sala PokeLauncher"))
        pw_row = QHBoxLayout()
        pw_row.setSpacing(6)
        self.room_pass = QLineEdit(objectName="Mono")
        self.room_pass.setPlaceholderText("Al azar en cada sala")
        self.room_pass.setToolTip("Va en la invitación y se pone sola en Azahar. Vacía: el launcher "
                                  "elige una distinta para cada sala.")
        regen = icon_button("refresh", "Poner una contraseña al azar", "icon")
        regen.clicked.connect(lambda: self.room_pass.setText(secrets.token_hex(3)))
        pw_row.addWidget(self.room_pass, 1)
        pw_row.addWidget(regen)
        self.room_port = QSpinBox()
        self.room_port.setRange(1024, 65000)
        self.room_port.setValue(int(self.config.data.get("online_port", online.DEFAULT_PORT)))
        self.room_port.setFixedWidth(110)
        self.room_max = QSpinBox()
        self.room_max.setRange(2, 8)
        self.room_max.setValue(4)
        self.room_max.setFixedWidth(110)
        self.host_net = QLineEdit(self.config.data.get("radmin_net", ""))
        self.host_net.setPlaceholderText("Va en la invitación")
        self.host_net_pass = QLineEdit(self.config.data.get("radmin_net_pass", ""))
        self.host_net_pass.setPlaceholderText("La de esa red")
        self.mode_box = Combo()
        self.mode_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        for i, (text, mode, tip) in enumerate((
                ("Preguntar siempre", "preguntar", "Eliges cada vez que creas una sala"),
                ("Automática", "iroh", "Sin router ni instalar nada. Usa los servidores gratuitos de iroh"),
                ("Radmin VPN", "radmin", "Los dos en la misma red de Radmin"),
                ("Con mi router", "router", "Abre el puerto de la sala en tu router mientras juegas. La "
                                            "invitación lleva tu IP"))):
            self.mode_box.addItem(text, mode)
            self.mode_box.setItemData(i, tip, Qt.ToolTipRole)
        self.mode_box.setCurrentIndex(max(0, self.mode_box.findData(
            self.config.data.get("online_modo", "preguntar"))))
        for title, w in (("Conexión", self.mode_box), ("Nombre", self.room_name),
                         ("Contraseña", pw_row), ("Jugadores", self.room_max),
                         ("Puerto", self.room_port), ("Red Radmin", self.host_net),
                         ("Su clave", self.host_net_pass)):
            lab = label(title, "muted")
            lab.setMinimumHeight(36)
            adv_form.addRow(lab, w)
        self.host_adv = Collapsible("Opciones de la sala", adv_w)
        self.host_adv.toggled.connect(self._host_mode)
        setup.body.addWidget(self.host_adv)
        setup.body.addStretch(1)
        self.host_steps_sw = self._what_happens([
            "Ryujinx se pone en modo multijugador con una clave solo para vosotros.",
            "Te damos la invitación para pasársela a tu amigo.",
            "Se abre el juego. No hace falta Radmin ni permisos de Windows.",
        ])
        self.host_steps_sw.setVisible(False)
        setup.foot.addWidget(self.host_steps_sw)
        self.host_steps = self._what_happens([
            "Eliges cómo os conectáis: automático o con Radmin VPN.",
            "Se abre la sala y Azahar, que entra solo en ella con tu nombre.",
            "Te damos la invitación para pasársela a tu amigo.",
        ])
        setup.foot.addWidget(self.host_steps)
        self.host_note = Callout("warn", "")
        self.host_note.text.setOpenExternalLinks(False)
        self.host_note.text.linkActivated.connect(lambda _l: self._reopen_guide())
        self.host_note.setVisible(False)
        setup.foot.addWidget(self.host_note)
        self.host_stack.addWidget(setup)

        # estado 2: sala abierta
        self.stop_btn = button("Cerrar sala", "stop", "danger")
        self.stop_btn.clicked.connect(self.stop_room)
        bottom = QWidget()
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        self.stop_btn.setFixedHeight(46)
        self.stop_btn.setMinimumWidth(170)
        bl.addWidget(self.stop_btn)
        bl.addStretch(1)
        live = Arm("Tu sala", bottom)
        ll = live.body
        self.live_cover = QLabel()
        self.live_game = label("", "h2", wrap=True)
        self.room_dot = StatusDot("live")
        self.room_state = label("Sala abierta", "live")
        self.players_label = label("", "muted", wrap=True, rich=True)
        st = QHBoxLayout()
        st.setSpacing(7)
        st.addWidget(self.room_dot)
        st.addWidget(self.room_state, 1)
        who = QVBoxLayout()
        who.setSpacing(5)
        who.addWidget(self.live_game)
        who.addLayout(st)
        who.addWidget(self.players_label)
        who.addStretch(1)
        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(self.live_cover, 0, Qt.AlignTop)
        head.addLayout(who, 1)
        ll.addLayout(head)
        ll.addSpacing(4)
        ll.addWidget(label("Invitación para tu amigo", "eyebrow"))
        self.invite_code = QLineEdit(objectName="Mono", readOnly=True)
        self.invite_code.setFixedHeight(40)
        ll.addWidget(self.invite_code)
        self.copy_invite_btn = button("Copiar invitación", "copy", "primary")
        self.copy_invite_btn.setFixedHeight(40)
        self.copy_invite_btn.clicked.connect(self._copy_invite)
        ll.addWidget(self.copy_invite_btn)
        self.conn_note = label("", "caption", wrap=True, rich=True)
        self.conn_note.setOpenExternalLinks(False)
        self.conn_note.linkActivated.connect(lambda _l: self._friend_cant())
        ll.addWidget(self.conn_note)
        self.host_status = Callout("info", "")
        self.host_status.text.setOpenExternalLinks(False)
        self.host_status.text.linkActivated.connect(lambda link: self._by_hand_link(link, True))
        ll.addWidget(self.host_status)
        self.room_log = QPlainTextEdit(objectName="Log", readOnly=True)
        self.room_log.setFixedHeight(110)
        self.room_log_box = Collapsible("Registro de la sala", self.room_log)
        ll.addWidget(self.room_log_box)
        ll.addStretch(1)
        self.host_stack.addWidget(live)

    def _show_room(self, g: Game, state: str):
        """Pasa el brazo izquierdo a «sala abierta»."""
        self.live_cover.setPixmap(cover_pixmap(g, 92, 92))
        self.live_game.setText(short_title(g))
        self.room_state.setText(state)
        self.host_stack.setCurrentIndex(1)
        self._update_stage()

    def _copy_invite(self):
        if self.invite:
            QApplication.clipboard().setText(self.invite.text())
            self.copy_invite_btn.setText("¡Copiada!")
            QTimer.singleShot(1800, lambda: self.copy_invite_btn.setText("Copiar invitación"))

    # --- Switch -------------------------------------------------------------------------------
    def _switch_room(self, passphrase: str, title_id: str) -> bool:
        """Deja Ryujinx con esa clave. False si no se puede (y ya se ha explicado por qué)."""
        exe = switch.ryujinx_exe(self.config)
        if not exe:
            QMessageBox.warning(self, "Hace falta Ryujinx", "El online de Switch solo funciona con "
                                "Ryujinx (Ajustes › Emuladores).")
            return False
        if procs.find(exe=exe):
            QMessageBox.information(self, "Ryujinx está abierto", "Cierra Ryujinx (guarda antes) y "
                                    "vuelve a pulsar el botón: así coge la sala nueva.")
            return False
        try:
            switch.no_update_prompt(exe)
            ok = switch.set_room(exe, passphrase, title_id)
        except OSError:
            logs.log.exception("Online: no se pudo escribir la configuración de Ryujinx")
            ok = False
        if not ok:
            QMessageBox.critical(self, "No se pudo preparar Ryujinx", "No he podido poner la sala en "
                                 "la configuración de Ryujinx. Mira el registro del launcher.")
        return ok

    def _my_version(self, g: Game) -> str:
        return switch.game_version(switch.ryujinx_exe(self.config), self.config["roms_dir"],
                                   g.title_id)

    @staticmethod
    def _seed(g: Game) -> str:
        return str(g.rando.get("seed", "?")) if g.randomized else ""

    def _start_switch(self, g: Game):
        phrase = online.new_passphrase()
        if not self._switch_room(phrase, g.title_id):
            return
        self.invite = online.SwitchInvite(phrase, g.entry.key, g.title, self._my_version(g),
                                          self._seed(g), netsetup.online_name(self.config))
        self.invite_code.setText(self.invite.code())
        self.invite_code.setCursorPosition(0)
        self._live_mode(True)
        self._show_room(g, "Sala lista")
        logs.log.info("Online: sala de Switch lista (%s)", g.title)
        pid, _fresh = self._launch(g)
        if pid:
            self.host_status.set_kind("ok")
            self.host_status.set_text(IN_GAME.get(g.entry.key, IN_GAME[""]))
        else:
            self.host_status.set_kind("warn")
            self.host_status.set_text("El juego no se ha abierto. La sala sigue puesta: ábrelo desde "
                                      "la Biblioteca cuando quieras.")

    def _live_mode(self, sw: bool):
        self.players_label.setVisible(not sw)
        self.conn_note.setVisible(not sw)
        self.room_log_box.setVisible(not sw)
        self.stop_btn.setText("Volver" if sw else "Cerrar sala")

    def _join_switch(self, inv: online.SwitchInvite, g: Game):
        if g.platform != "switch" or not online.compatible(inv.key, g.entry.key):
            QMessageBox.warning(self, "No es el mismo juego", f"Tu amigo juega a {inv.game}. Elige ese "
                                "juego o su pareja en «Tu juego».")
            return
        mine = self._my_version(g)
        notes = []
        if inv.version and mine != inv.version:
            notes.append("• No tenéis la misma versión del juego: poned los dos la última "
                         "actualización, o no os veréis.")
        if inv.seed != self._seed(g):
            notes.append("• No jugáis al mismo random (o uno juega al original): el combate puede "
                         "fallar o cortarse.")
        if notes and QMessageBox.question(self, "Ojo antes de entrar", "\n\n".join(notes) +
                                          "\n\n¿Entrar de todas formas?") != QMessageBox.Yes:
            return
        if not self._switch_room(inv.passphrase, g.title_id):
            return
        logs.log.info("Online: entrando en una sala de Switch (%s)", g.title)
        pid, _fresh = self._launch(g)
        if pid:
            self.joined = g.id
            self._update_stage()
            self._show_join("ok", "Estás en la sala. " + IN_GAME.get(g.entry.key, IN_GAME[""]))
        else:
            self._show_join("warn", "El juego no se ha abierto. La sala sigue puesta: ábrelo desde "
                                    "la Biblioteca cuando quieras.")

    def start_room(self):
        g = self._game(self.host_game)
        if g and g.platform == "switch":
            if not self.busy:
                self._start_switch(g)
            return
        exe = online.room_exe(self.config)
        if not g or self.busy:
            return
        if not exe:
            QMessageBox.warning(self, "Falta azahar-room",
                                "No encuentro azahar-room.exe junto a Azahar. Revisa la ruta de "
                                "Azahar en Ajustes.")
            return
        self.friend_failed = False
        mode = self.mode_box.currentData()
        self.config.data["online_modo"] = mode
        if mode == "preguntar":
            self._ask_way()
        else:
            self._go(mode, g, exe)

    def _ask_way(self):
        """¿Automática o Radmin? Solo lo elige quien crea la sala."""
        dlg = self.asking = ConnectionDialog(self._context(0).radmin, self)

        def chosen(mode: str, always: bool):
            if always:
                self.mode_box.setCurrentIndex(self.mode_box.findData(mode))
                self.config.data["online_modo"] = mode
                self.config.save()
            g, exe = self._game(self.host_game), online.room_exe(self.config)
            if g and exe and not self.busy:
                self._go(mode, g, exe)
        dlg.chosen.connect(chosen)
        dlg.finished.connect(lambda _r: dlg.deleteLater())
        dlg.open()

    def _go(self, mode: str, g: Game, exe):
        self._drop_host_link()
        port = self.room_port.value()
        logs.log.info("Online: crear sala por «%s»", mode)
        if mode == "radmin":
            self._radmin_room(g, exe)
        elif mode == "router":
            self.host_way = mode
            self._go_direct(g, exe, port)
        else:
            self.host_way = mode
            self._go_auto(g, exe, port)

    # --- conexión automática ----------------------------------------------------------------------
    def _go_auto(self, g: Game, exe, port: int):
        self._set_host_busy(True, "Preparando la conexión…")
        dlg = self.guide                    # si se prueba desde la guía y la cierran, se deja
        link = self.host_link = Bridge.host(port, self)

        def done(tunnel: str, why: str):
            self._set_host_busy(False)
            if why or dlg is not self.guide:
                self._drop_host_link()
                if dlg is self.guide:
                    self._link_failed(why, port)
                return
            self.tunnel = tunnel
            self._close_guide()
            self._open_room(g, exe, port)
        link.ready.connect(lambda tunnel: done(tunnel, ""))
        link.failed.connect(lambda why: done("", why))
        link.lost.connect(self._host_link_lost)
        link.start()

    def _link_failed(self, why: str, port: int, guest: bool = False):
        c = self._context(port)
        cause = "offline" if not c.local_ip else "no_bridge" if why == "no_arranca" else \
            "silent" if guest and why == "no_contesta" else "no_auto_guest" if guest else "no_auto"
        self._show_guide(cause, c, guest=guest)

    def _host_link_lost(self):
        self._drop_host_link()
        if self.room:
            self.conn_note.setText("")
            self.host_status.set_kind("error")
            self.host_status.set_text("Se ha cortado la conexión automática. Guarda en el juego, cierra "
                                      "Azahar, pulsa <b>Cerrar sala</b> y crea otra: la invitación cambia.")

    def _drop_host_link(self):
        link, self.host_link, self.tunnel = self.host_link, None, ""
        if link:
            link.stop()

    def _drop_guest_link(self):
        link, self.guest_link, self.link_game = self.guest_link, None, ("", False)
        if link:
            link.stop()

    def _join_auto(self, inv: online.Invite, g: Game):
        """Entra por la conexión automática: la sala de tu amigo contesta en este mismo PC."""
        self._drop_guest_link()
        self.busy = True
        self.join_btn.setEnabled(False)
        self.join_btn.setText("Conectando…")
        self._show_join("info", "Conectando con el PC de tu amigo…")
        link = self.guest_link = Bridge.guest(inv.tunnel, online.DEFAULT_PORT, self)

        def failed(why: str):
            self._join_idle()
            self._drop_guest_link()
            self._show_join("warn", "No he podido llegar a la sala de tu amigo. Que compruebe que la tiene "
                                    "<b>abierta</b> y que te ha pasado la <b>última</b> invitación.")
            self._link_failed(why, online.DEFAULT_PORT, guest=True)

        def answered(ok: bool, port: int):
            if link is not self.guest_link:
                return
            if not ok:
                failed("no_contesta")
                return
            self._join_idle()
            self.link_game = (g.id, False)
            self._enter_room(g, "127.0.0.1", port)
        link.ready.connect(lambda port: run_async(
            self, lambda: upnp.room_answers("127.0.0.1", port), lambda ok: answered(ok, port),
            lambda _m: answered(False, port)))
        link.failed.connect(failed)
        link.lost.connect(self._guest_link_lost)
        link.start()

    def _guest_link_lost(self):
        self._drop_guest_link()
        self._join_idle()
        self.joined = None
        self._update_stage()
        self._show_join("warn", "Se ha cortado la conexión con la sala. Guarda en el juego, cierra Azahar y "
                                "pulsa «Unirse y jugar» otra vez. Si tu amigo ha creado otra sala, pídele "
                                "la invitación nueva.")

    def _go_direct(self, g: Game, exe, port: int):
        ips = [ip for _n, ip in online.local_ips() if ip != self.my_ip]
        rule = dict(self.config.data.get("online_manual") or {})
        self._set_host_busy(True, "Preparando la conexión…")
        dlg = self.guide                    # si se prueba desde la guía y la cierran, se deja

        def done(r):
            if dlg is not self.guide:
                self._set_host_busy(False)
                if isinstance(r[0], upnp.Mapping):
                    run_async(self, lambda: upnp.close_port(r[0]), lambda _ok: None, lambda _m: None)
                return
            self._direct_done(*r, g, exe, port)
        run_async(self, lambda: self._try_direct(port, ips, rule), done,
                  lambda _m: done(("refused", self._context(port))))

    def _try_direct(self, port: int, ips: list[str], rule: dict):
        """En otro hilo: (resultado, datos para la guía). El resultado es el puerto abierto, la IP
        pública y el puerto si la regla está puesta a mano, o la causa de que no se pueda."""
        ip = upnp.main_ip()
        if rule and ip and rule == {"ip": ip, "port": port}:
            pub = upnp.public_ip()
            return ((pub, port), None) if pub else ("no_ip", self._context(port))
        try:
            return upnp.open_port(port, ips), None
        except upnp.UpnpError as e:
            logs.log.info("Online: sin conexión directa (%s)", e)
            why = "offline" if ip is None else "moved" if rule and e.why in ("no_router", "refused") \
                else e.why
            return why, self._context(port)

    def _context(self, port: int) -> online_guide.Context:
        ip = upnp.main_ip() or ""
        installed = netsetup.radmin_installed() or sys.platform != "win32"
        return online_guide.Context(
            port, ip, upnp.gateway(ip) if ip else "", dict(self.config.data.get("online_manual") or {}),
            radmin="on" if self.my_ip else "off" if installed else "missing",
            friend_failed=self.friend_failed)

    def _direct_done(self, result, context, g: Game, exe, port: int):
        self._set_host_busy(False)
        if isinstance(result, str):
            self._show_guide(result, context)
            return
        self._close_guide()
        if isinstance(result, upnp.Mapping):
            self._set_mapping(result)
            logs.log.info("Online: puerto %s abierto en el router", result.ext_port)
        else:
            self.manual = result
            logs.log.info("Online: sala con la regla del router puesta a mano (puerto %s)", port)
        self._check_firewall(g, exe, port)

    # --- guía cuando algo no conecta ------------------------------------------------------------
    def _show_guide(self, why: str, context: online_guide.Context, start: str = "",
                    guest: bool = False):
        """Abre la guía o, si ya está abierta, le cuenta lo que ha pasado al volver a probar."""
        if self.guide:
            self.guide.show_cause(why, context)
            return
        logs.log.info("Online: guía abierta (%s)", why)
        dlg = self.guide = OnlineGuideDialog(why, context, start, self)
        dlg.guest = guest                        # la ha abierto quien se une, no quien crea
        dlg.chosen.connect(self._guide_action)
        dlg.finished.connect(lambda _r: self._guide_closed(dlg))
        dlg.open()

    def _guide_closed(self, dlg: OnlineGuideDialog):
        if self.guide is dlg:                    # la han cerrado sin resolverlo
            self.guide = None
            if not dlg.guest and dlg.why != "friend_cant":
                self._set_guide_note(dlg.why, dlg.step.id, dlg.guide.short)
        dlg.deleteLater()

    def _close_guide(self):
        dlg, self.guide = self.guide, None
        if dlg:
            dlg.accept()

    def _set_guide_note(self, why: str, step: str = "", short: str = ""):
        """El aviso que se queda en la pestaña mientras no se arregle."""
        self.guide_for = (why, step)
        if why:
            self.host_note.set_text(f"<b>La sala no se ha creado.</b> {short} "
                                    "<a href='guide'>Ver cómo arreglarlo</a>")
        self._host_mode()

    def _reopen_guide(self):
        why, step = self.guide_for
        if why and not self.busy:
            self._show_guide(why, self._context(self.room_port.value()), step)

    def _friend_cant(self):
        """El anfitrión tiene la sala abierta y su amigo no entra."""
        if not self.room or self.busy:
            return
        port = self.room_port.value()
        c = self._context(port)
        c.firewall = bool(self.host_link) or \
            netsetup.firewall_ready(port, online.room_exe(self.config), bool(self.mapping or self.manual))
        if self.manual:
            c.public_hint = ".".join(self.manual[0].split(".")[:2]) + "."
        else:
            c.rule = {}
        self._show_guide("friend_cant", c)

    def _guide_action(self, action: str):
        dlg, g, exe = self.guide, self._game(self.host_game), online.room_exe(self.config)
        port = self.room_port.value()
        logs.log.info("Online: en la guía se elige «%s»", action)
        if action == "copy_invite":
            self._copy_invite()
            dlg.say("ok", "Invitación copiada. Pégasela a tu amigo.")
        elif action == "open_radmin":
            self._close_guide()
            self.open_radmin()
        elif action == "firewall":
            dlg.set_busy(True, "Pidiendo permiso…")

            def done(ok):
                if self.guide is dlg:
                    dlg.set_busy(False)
                    dlg.say("ok" if ok else "warn", "Permiso puesto. Dile a tu amigo que pruebe otra vez."
                            if ok else "No se ha puesto el permiso. Pulsa otra vez y elige «Sí» cuando "
                                       "Windows pregunte.")
            run_async(self, lambda: netsetup.setup_firewall(port, exe, True), done,
                      lambda _m: done(False))
        elif action == "shared_ip":                  # la regla a mano no sirve: la IP es compartida
            self.stop_room()
            self._forget_rule()
            dlg.show_cause("cgnat", self._context(port))
        elif action == "host":
            self._close_guide()
            self._host_instead()
        elif action == "retry" and dlg.guest:
            self._close_guide()
            self.join_room()
        elif not g or not exe or self.busy:
            return
        elif action in ("radmin", "radmin_restart"):
            self._close_guide()
            # Si hay que instalarlo o encenderlo, el aviso sigue ahí para retomarlo en ese paso
            self._set_guide_note("" if self.room else dlg.why, "radmin", dlg.guide.short)
            if self.room:
                self.stop_room()
            self._radmin_room(g, exe)
        elif action in ("auto", "router") or action == "retry" and self.host_way == "iroh":
            self.host_way = "iroh" if action == "retry" else {"auto": "iroh"}.get(action, action)
            dlg.set_busy(True)
            self._go(self.host_way, g, exe)
        elif action in ("retry", "manual_done"):
            if action == "manual_done":
                ip = upnp.main_ip()
                if ip:
                    self.config.data["online_manual"] = {"ip": ip, "port": port}
                    self.config.save()
            dlg.set_busy(True)
            self._go_direct(g, exe, port)

    def _forget_rule(self):
        self.config.data["online_manual"] = {}
        self.config.save()

    def _host_instead(self):
        """El que iba a unirse crea la sala: a su amigo no le funciona."""
        at = self.host_game.findData(self.join_game.currentData())
        if at >= 0:
            self.host_game.setCurrentIndex(at)
        g, exe = self._game(self.host_game), online.room_exe(self.config)
        if self.room is not None:
            self._show_join("info", "Ya tienes tu sala abierta: pásale la invitación a tu amigo.")
        elif not exe or not g or g.platform != "3ds":
            self.start_room()                    # explica qué falta
        else:
            self.friend_failed = True
            self._go("iroh", g, exe)

    # el puerto abierto se apunta en la configuración: si el launcher muere, se cierra al volver
    def _set_mapping(self, m: upnp.Mapping | None):
        self.mapping = m
        self.config.data["online_puerto"] = m.to_dict() if m else {}
        self.config.save()
        if m:
            self.renew_timer.start()
        else:
            self.renew_timer.stop()

    def _renew_port(self):
        m = self.mapping
        if m:
            run_async(self, lambda: upnp.renew(m), lambda _ok: None, lambda _m: None)

    def _close_leftover_port(self):
        old = self.config.data.get("online_puerto")
        if old:
            self.config.data["online_puerto"] = {}
            run_async(self, lambda: upnp.close_port(old), lambda _ok: None, lambda _m: None)

    def _close_port(self, wait: bool = False):
        self.manual = None
        m = self.mapping
        if not m:
            return
        self._set_mapping(None)
        if wait:
            upnp.close_port(m, 2)
        else:
            run_async(self, lambda: upnp.close_port(m), lambda _ok: None, lambda _m: None)

    def _radmin_room(self, g: Game, exe):
        if not self.my_ip:
            if not (netsetup.radmin_installed() or sys.platform != "win32"):
                self.install_radmin()
                return
            res = QMessageBox.question(
                self, "Radmin VPN desconectado",
                "Radmin VPN no está conectado, así que tu amigo no podrá entrar desde otra casa.\n\n"
                "Ábrelo, enciéndelo (ON) y entra en la red que compartís. ¿Abrir Radmin ahora?",
                QMessageBox.Yes | QMessageBox.Ignore | QMessageBox.Cancel)
            if res == QMessageBox.Yes:
                self.open_radmin()
                return
            if res != QMessageBox.Ignore:
                return
        self._check_firewall(g, exe, self.room_port.value())

    def _check_firewall(self, g: Game, exe, port: int):
        direct = bool(self.mapping or self.manual)
        if not netsetup.firewall_ready(port, exe, direct):
            scope = ("Solo se abre el puerto de la sala, y solo para el programa de salas de Azahar."
                     if direct else "Solo se abre el puerto de la sala y solo para la red de Radmin y "
                                    "la de tu casa.")
            res = QMessageBox.information(
                self, "Permiso del firewall",
                "Para que tu amigo pueda entrar en tu sala, Windows tiene que dejar pasar la "
                f"conexión. {scope}\n\nAhora te saldrá el aviso de permisos de Windows: pulsa «Sí». "
                "Solo hace falta la primera vez.", QMessageBox.Ok | QMessageBox.Cancel)
            if res != QMessageBox.Ok:
                self._close_port()
                return
            self._set_host_busy(True, "Configurando el firewall…")
            run_async(self, lambda: netsetup.setup_firewall(port, exe, direct),
                      lambda ok: self._firewall_done(ok, g, exe, port),
                      lambda _m: self._firewall_done(False, g, exe, port))
            return
        self._open_room(g, exe, port)

    def _set_host_busy(self, busy: bool, text: str = ""):
        self.busy = busy
        self.host_btn.setEnabled(not busy and bool(self.games))
        self.host_btn.setText(text or "Crear sala y jugar")

    def _firewall_done(self, ok: bool, g, exe, port):
        self._set_host_busy(False)
        if not ok and QMessageBox.question(
                self, "Firewall sin configurar",
                "No se han podido poner las reglas del firewall (¿cancelaste el aviso de "
                "Windows?). Puede que tu amigo no consiga entrar.\n\n¿Abrir la sala de todas "
                "formas?") != QMessageBox.Yes:
            self._close_port()
            return
        self._open_room(g, exe, port)

    def _open_room(self, g: Game, exe, port: int):
        password = self.room_pass.text().strip()
        if (self.mapping or self.manual or self.host_link) and not password:
            password = secrets.token_hex(4)         # entra gente de fuera: siempre con contraseña
        name = self.room_name.text().strip() or "Sala PokeLauncher"
        self.config.data["online_room_name"] = name
        self.config.data["online_port"] = port
        self.config.data["radmin_net"] = self.host_net.text().strip()
        self.config.data["radmin_net_pass"] = self.host_net_pass.text().strip()
        self.config.save()
        logs_dir = DATA_DIR / "online"
        logs_dir.mkdir(parents=True, exist_ok=True)
        ban_file = logs_dir / "baneados.txt"
        if not ban_file.exists():
            ban_file.write_text("", encoding="utf-8")
        args = online.room_args(name, port, password, g.title, g.title_id, self.room_max.value(),
                                logs_dir / "sala.log", ban_file)
        self.room_log.clear()
        self.players = []
        self.host_result = ""
        self.room = QProcess(self)
        self.room.setProgram(str(exe))
        self.room.setArguments(args)
        self.room.setWorkingDirectory(str(exe.parent))
        self.room.setProcessChannelMode(QProcess.MergedChannels)
        self.room.readyReadStandardOutput.connect(self._room_output)
        self.room.finished.connect(self._room_finished)
        self.room.start()
        if self.room.waitForStarted(5000):
            procs.adopt(self.room.processId())
        else:
            QMessageBox.critical(self, "Error", f"No se pudo crear la sala: {self.room.errorString()}")
            self.room = None
            self._close_port()
            self._drop_host_link()
            return
        self._set_guide_note("")
        self._live_mode(False)
        if not self.host_link:                      # por la automática no se entra por la red del PC
            self._start_probe(port, name)
        logs.log.info("Online: sala abierta en el puerto %s (%s)", port, g.title)

        ip = self.my_ip or next((i for _, i in online.local_ips()), "127.0.0.1")
        me = netsetup.online_name(self.config)
        self.invite = online.Invite(ip, port, password, g.title,
                                    self.config.data.get("radmin_net", ""),
                                    self.config.data.get("radmin_net_pass", ""), me)
        if self.host_link:
            self.invite = online.Invite("", port, password, g.title, host=me, tunnel=self.tunnel)
        elif self.mapping:
            m = self.mapping
            self.invite = online.Invite(m.public_ip, m.ext_port, password, g.title, host=me, direct=True,
                                        backup=f"{self.my_ip}:{port}" if self.my_ip else "")
        elif self.manual:
            self.invite = online.Invite(*self.manual, password, g.title, host=me, direct=True,
                                        backup=f"{self.my_ip}:{port}" if self.my_ip else "")
        help_link = " <a href='friend'>¿Tu amigo no consigue entrar?</a>"
        self.conn_note.setText(
            "Conexión automática: tu amigo solo tiene que pegarla. Tu IP no va escrita en ella, pero él y el "
            "servidor de iroh pueden verla: pásasela <b>solo a colegas</b>." + help_link if self.host_link else
            "Conexión directa: la invitación lleva tu IP, así que pásasela <b>solo a colegas</b>. El "
            "puerto se cierra al cerrar la sala." + help_link if self.mapping else
            "Conexión directa con la regla de tu router. La invitación lleva tu IP: pásasela <b>solo a "
            "colegas</b>." + help_link if self.manual else
            "Por <b>Radmin VPN</b>: tu amigo tiene que estar en la misma red.")
        self.invite_code.setText(self.invite.code())
        self._update_players()
        self._show_room(g, "Sala abierta")
        QTimer.singleShot(0, lambda: self.invite_code.setCursorPosition(0))
        self.host_btn.setEnabled(False)

        self._azahar_ready(lambda: self._host_enter(g, port, password), self.host_status)

    def _azahar_ready(self, then, note: Callout):
        """La primera vez abre y cierra Azahar para que exista su configuración."""
        if not netsetup.needs_first_run(self.config):
            then()
            return
        note.set_kind("info")
        note.set_text("Preparando Azahar por primera vez: se abre y se cierra solo, no toques nada…")
        run_async(self, lambda: netsetup.first_run(self.config), lambda _ok: then(), lambda _m: then())

    def _host_enter(self, g: Game, port: int, password: str):
        if self.room is None:
            return                              # han cerrado la sala mientras tanto
        # El anfitrión entra en su propia sala por la red local del PC
        prep = netsetup.prepare_azahar(self.config, "127.0.0.1", port)
        if password:
            QApplication.clipboard().setText(password)
        self.host_status.set_kind("info")
        self.host_status.set_text("Abriendo Azahar y entrando en tu sala. No pulses nada hasta que entre.")
        launched = self._launch(g)

        def enter():
            self._connect_azahar(launched, "127.0.0.1", port, password,
                                 lambda r: self._host_connected(r, prep))
        self.host_again = enter
        enter()

    def _host_connected(self, result: str, prep: dict):
        self.host_prep = prep
        if netsetup.online_name(self.config) in self.players:
            result = "ok"                       # manda la sala: si ya te ve dentro, has entrado
        self.host_result = result
        if result == "error":
            kind, text = "error", ("Azahar no ha podido entrar en tu sala. En su ventana, pulsa "
                                   "<b>Aceptar</b>, deja la dirección en <b>127.0.0.1</b> y pulsa "
                                   "<b>Conectar</b>.")
            if not prep.get("name"):
                text += (" Es la primera vez que abres Azahar: así ya tendrá tu nombre "
                         f"«{prep.get('name_value')}».")
        else:
            kind, text = CONNECT_RESULT.get(result, CONNECT_RESULT["manual"])
            text = text.replace("{ip}", "<b>127.0.0.1</b>").replace("{port}", f"<b>{self.room_port.value()}</b>")
            if result == "ok":
                text += " Cuando entre tu amigo, saldrá aquí arriba." + where_3ds(self._game(self.host_game))
        text += by_hand(result, self.invite.password if self.invite else "")
        self.host_status.set_kind(kind)
        self.host_status.set_text(text)

    def _by_hand_link(self, link: str, host: bool):
        if link == "copy":
            password = (self.invite.password if self.invite else "") if host else self.join_pass.text().strip()
            QApplication.clipboard().setText(password)
            return
        again = self.host_again if host else self.guest_again
        if again:
            text = "Entrando en la sala. No pulses nada hasta que entre."
            if host:
                self.host_status.set_kind("info")
                self.host_status.set_text(text)
            else:
                self._show_join("info", text)
            again()

    def _start_probe(self, port: int, name: str):
        self._stop_probe()
        server = QTcpServer(self)
        hello = netsetup.PROBE_HELLO + b" " + name.encode("utf-8", "replace")

        def answer():
            while server.hasPendingConnections():
                sock = server.nextPendingConnection()
                sock.write(hello)
                sock.flush()
                sock.disconnectFromHost()
        server.newConnection.connect(answer)
        if server.listen(QHostAddress.Any, port + netsetup.PROBE_OFFSET):
            self.probe_server = server
        else:
            logs.log.warning("Online: no se pudo abrir el puerto de comprobación %s",
                             port + netsetup.PROBE_OFFSET)
            server.deleteLater()

    def _stop_probe(self):
        if self.probe_server:
            self.probe_server.close()
            self.probe_server.deleteLater()
            self.probe_server = None

    def _room_output(self):
        text = bytes(self.room.readAllStandardOutput()).decode("utf-8", "replace")
        for line in text.splitlines():
            m = JOIN_RE.search(line)
            if m:
                who = m.group(1).split(" (")[0].strip()
                if m.group(2) == "joined" and who not in self.players:
                    self.players.append(who)
                elif m.group(2) != "joined" and who in self.players:
                    self.players.remove(who)
                logs.log.info("Online: %s %s", who, "entra" if m.group(2) == "joined" else "sale")
                self._update_players()
                if who in self.players and who == netsetup.online_name(self.config) \
                        and self.host_result not in ("", "ok"):
                    self._host_connected("ok", self.host_prep)       # lo ha arreglado a mano
        self.room_log.appendPlainText(logs.anonymize(text.rstrip()))

    def _update_players(self):
        if self.players:
            names = ", ".join(html.escape(p) for p in self.players)
            self.players_label.setText(f"En la sala: <b>{names}</b>")
        else:
            self.players_label.setText("En la sala no hay nadie todavía")
        self._update_stage()

    def _room_finished(self, code, _status):
        self.room_log.appendPlainText(f"Sala cerrada (código {code}).")
        if self.room:
            self.room.deleteLater()
        self.room = None
        self.invite = None
        self._stop_probe()
        self._close_port()
        self._drop_host_link()
        self.players = []
        self.host_stack.setCurrentIndex(0)
        self.host_btn.setEnabled(bool(self.games))
        self._update_stage()

    def stop_room(self):
        if not self.room:
            self.host_stack.setCurrentIndex(0)       # sala de Switch: no hay nada que cerrar
            self._update_stage()
            return
        self.room.write(b"q\n")        # el servidor se cierra con Q+Enter
        if not self.room.waitForFinished(3000):
            self.room.kill()
            self.room.waitForFinished(2000)

    def hosting(self) -> bool:
        return self.room is not None

    def room_of(self, g: Game) -> str:
        """Si `g`, abierto, juega online: «mia» (sala de Azahar de este PC), «otra» (la de un amigo o
        una de Switch, que vive dentro de Ryujinx) o «»."""
        if self.room is not None and g.platform == "3ds":
            return "mia"
        hosting_switch = (g.platform == "switch" and isinstance(self.invite, online.SwitchInvite)
                          and self.host_stack.currentIndex() == 1)
        return "otra" if hosting_switch or g.id in (self.joined, self.link_game[0]) else ""

    def shutdown(self):
        """Al cerrar el launcher: cierra la sala y, según el ajuste, Radmin VPN."""
        self.timer.stop()
        m, self.mapping = self.mapping, None     # se cierra aquí mismo, sin otro hilo
        self.stop_room()
        self._drop_host_link()
        self._drop_guest_link()
        self.mapping = m
        self._close_port(wait=True)
        self._stop_probe()
        mode = self.config.data.get("radmin_al_salir", "si_lo_abri")
        if mode == "siempre" or (mode == "si_lo_abri" and self.radmin_opened):
            procs.kill_pids(pid for pid, _ in procs.find(exe=netsetup.RADMIN_GUI))

    # --- unirse -------------------------------------------------------------------------------
    def _build_join(self) -> QWidget:
        self.join_btn = button("Unirse y jugar", "play", "primary", "lg")
        self.join_btn.side = "left"
        self.join_btn.clicked.connect(self.join_room)
        frame = Arm("Unirse a una sala", self.join_btn, mirror=True)
        lay, foot = frame.body, frame.foot
        self.no_games_join = self._no_games_note()
        lay.addWidget(self.no_games_join)
        lay.addWidget(label("Invitación", "eyebrow"))

        self.paste = QPlainTextEdit(objectName="Mono")
        self.paste.setPlaceholderText("Pega aquí la invitación de tu amigo")
        self.paste.setLineWrapMode(QPlainTextEdit.NoWrap)      # es un código: basta con ver el inicio
        self.paste.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.paste.setFixedHeight(64)
        self.paste.textChanged.connect(self._parse_paste)
        lay.addWidget(self.paste)
        self.paste_state = label("", "caption", rich=True)
        self.paste_state.setVisible(False)
        lay.addWidget(self.paste_state)

        self.radmin_hint = Callout("warn", "")
        self.radmin_hint.text.setOpenExternalLinks(False)
        self.radmin_hint.text.linkActivated.connect(self._hint_link)
        self.radmin_hint.setVisible(False)
        lay.addWidget(self.radmin_hint)

        self.join_game = Combo()
        self.join_game.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.join_game.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.join_game.setMinimumContentsLength(8)
        lay.addWidget(label("Tu juego", "eyebrow"))
        lay.addWidget(self.join_game)

        adv_w = QWidget()
        adv = self._form()
        adv.setContentsMargins(0, 0, 0, 0)
        adv_w.setLayout(adv)
        self.join_ip = QLineEdit(objectName="Mono")
        self.join_ip.setPlaceholderText("26.x.x.x")
        self.join_port = QSpinBox()
        self.join_port.setRange(1024, 65000)
        self.join_port.setValue(online.DEFAULT_PORT)
        self.join_port.setFixedWidth(110)
        self.join_pass = QLineEdit(objectName="Mono")
        self.join_pass.setPlaceholderText("Sin contraseña")
        adv.addRow(label("IP", "muted"), self.join_ip)
        adv.addRow(label("Puerto", "muted"), self.join_port)
        adv.addRow(label("Contraseña", "muted"), self.join_pass)
        self.join_adv = Collapsible("Datos de la sala", adv_w)
        lay.addWidget(self.join_adv)
        lay.addStretch(1)
        self.join_steps_sw = self._what_happens([
            "Ryujinx se pone en la sala de tu amigo. No hace falta Radmin.",
            "Se abre tu juego y ya podéis veros desde su menú de juego local.",
        ])
        self.join_steps_sw.setVisible(False)
        foot.addWidget(self.join_steps_sw)
        self.join_steps = self._what_happens([
            "Se comprueba que llegas a la sala de tu amigo.",
            "Se abre Azahar con tu juego y entra solo en la sala.",
            "En el juego, busca a tu amigo donde pone abajo, en «Dentro del juego».",
        ])
        foot.addWidget(self.join_steps)
        self.join_info = Callout("info", "")
        self.join_info.text.setOpenExternalLinks(False)
        self.join_info.text.linkActivated.connect(lambda link: self._by_hand_link(link, False))
        self.join_info.setVisible(False)
        foot.addWidget(self.join_info)
        return frame

    def _parse_paste(self):
        text = self.paste.toPlainText().strip()
        self.pending_invite = None
        self.switch_invite = online.parse_switch_invite(text)
        sw = self.switch_invite is not None
        inv = None if sw else online.parse_invite(text)
        self.join_adv.setVisible(not sw and not (inv and inv.tunnel))     # la automática no lleva IP
        self.join_info.setVisible(False)
        self.join_steps.setVisible(not sw)
        self.join_steps_sw.setVisible(sw)
        if sw:
            self._show_switch_invite(self.switch_invite)
            self._update_join_hint()
            return
        if not text:
            self.paste_state.setVisible(False)
            self._update_join_hint()
            return
        self.paste_state.setVisible(True)
        if not inv:
            self.paste_state.setText(f"<b style='color:{theme.WARN}'>!</b> No reconozco "
                                     "la invitación. Puedes poner los datos a mano en «Datos de "
                                     "la sala».")
            self._update_join_hint()
            return
        self.pending_invite = inv
        self.join_ip.setText(inv.ip)
        self.join_port.setValue(inv.port)
        self.join_pass.setText(inv.password)
        who = f" de <b>{html.escape(inv.host)}</b>" if inv.host else ""
        game_txt = f": {html.escape(inv.game)}" if inv.game else ""
        self.paste_state.setText(f"<b style='color:{theme.GREEN}'>✓</b> Invitación{who}"
                                 f"{game_txt}")
        if inv.game:
            idx = next((i for i, g in enumerate(self.games) if g.title == inv.game
                        and not g.randomized), -1)
            if idx < 0:
                idx = next((i for i, g in enumerate(self.games) if g.title == inv.game), -1)
            if idx >= 0:
                self.join_game.setCurrentIndex(idx)
            else:
                self.paste_state.setText(self.paste_state.text() +
                                         f" <span style='color:{theme.WARN}'>(no lo tienes: "
                                         "necesitáis el mismo juego o su pareja)</span>")
        self._update_join_hint()

    def _show_switch_invite(self, inv: online.SwitchInvite):
        who = f" de <b>{html.escape(inv.host)}</b>" if inv.host else ""
        text = (f"<b style='color:{theme.GREEN}'>✓</b> Invitación{who}: "
                f"{html.escape(inv.game)}{' (random)' if inv.seed else ''}")
        mine = [g for g in self.games if g.platform == "switch"
                and online.compatible(inv.key, g.entry.key)]
        mine.sort(key=lambda g: (self._seed(g) != inv.seed, g.entry.key != inv.key))
        if mine:
            self.join_game.setCurrentIndex(self.join_game.findData(mine[0].id))
        else:
            text += (f" <span style='color:{theme.WARN}'>(no lo tienes: necesitáis el mismo juego "
                     "o su pareja)</span>")
        self.paste_state.setText(text)
        self.paste_state.setVisible(True)

    def _update_join_hint(self):
        """Si no estás en Radmin, explica cómo entrar en la red del anfitrión."""
        if not hasattr(self, "radmin_hint"):
            return
        inv = self.pending_invite
        if self.my_ip or not inv or inv.direct or inv.tunnel:
            self.radmin_hint.setVisible(False)
            if hasattr(self, "join_info") and self.join_info.isHidden() and not self.switch_invite:
                self.join_steps.setVisible(True)
            return
        if not (netsetup.radmin_installed() or sys.platform != "win32"):
            text = ("Te falta <b>Radmin VPN</b>. <a href='install'>Instalarlo ahora</a> (el launcher "
                    "lo descarga e instala).")
        else:
            text = "Entra en Radmin VPN: <a href='open'>ábrelo</a> y enciéndelo (ON)."
        if inv.net:
            pw = (f", contraseña <b>{html.escape(inv.net_pass)}</b> "
                  f"(<a href='copypass'>copiar</a>)") if inv.net_pass else ""
            text += (f"<br>Luego <i>Red › Unirse a una red existente</i>: red "
                     f"<b>{html.escape(inv.net)}</b> (<a href='copynet'>copiar</a>){pw}.")
        else:
            text += "<br>Luego únete a la red de Radmin de tu amigo (te dirá el nombre y la contraseña)."
        text = ("<b>Antes de instalar nada</b>, prueba a <a href='host'>crear tú la sala</a>: con "
                "la conexión automática no hace falta Radmin.<br>") + text
        text += "<br>Esto se actualiza solo cuando estés conectado."
        self.radmin_hint.set_text(text)
        self.radmin_hint.setVisible(True)
        self.join_steps.setVisible(False)          # primero lo de Radmin; luego ya se pulsa

    def _hint_link(self, link: str):
        inv = self.pending_invite
        if link == "host":
            if not self.busy:
                self._host_instead()
        elif link == "install":
            self.install_radmin()
        elif link == "open":
            self.open_radmin()
        elif link == "copynet" and inv:
            QApplication.clipboard().setText(inv.net)
        elif link == "copypass" and inv:
            QApplication.clipboard().setText(inv.net_pass)

    def join_room(self):
        ip = self.join_ip.text().strip()
        g = self._game(self.join_game)
        if self.switch_invite:
            if g and not self.busy:
                self._join_switch(self.switch_invite, g)
            return
        if g and g.platform == "switch":
            QMessageBox.warning(self, "Falta la invitación", "Pega la invitación de tu amigo. Si no "
                                "la tienes, crea tú la sala y pásasela.")
            return
        if self.pending_invite and self.pending_invite.tunnel:
            if g and not self.busy:
                self._join_auto(self.pending_invite, g)
            return
        if not online.valid_ip(ip):
            QMessageBox.warning(self, "Falta la invitación",
                                "Pega la invitación de tu amigo (o pon su IP en «Datos de la "
                                "sala»).")
            return
        if not g or self.busy:
            return
        if ip.startswith(online.RADMIN_PREFIX) and not self.my_ip:
            self._update_join_hint()
            self._show_guide("needs_radmin", self._context(self.join_port.value()), guest=True)
            return
        port = self.join_port.value()
        inv = self.pending_invite
        if inv and inv.direct and (inv.ip, inv.port) == (ip, port):
            self.busy = True
            self.join_btn.setEnabled(False)
            self.join_btn.setText("Comprobando conexión…")
            self._show_join("info", "Comprobando que llegas a la sala de tu amigo…")
            run_async(self, lambda: self._find_room(inv),
                      lambda addr: self._found_room(addr, g, inv),
                      lambda _m: self._found_room(None, g, inv))
            return
        self.busy = True
        self.join_btn.setEnabled(False)
        self.join_btn.setText("Comprobando conexión…")
        self._show_join("info", f"Comprobando que llegas al PC de tu amigo ({ip})…")
        run_async(self, lambda: netsetup.probe(ip, port),
                  lambda ok: self._probed(ok, g, ip, port),
                  lambda _m: self._probed(False, g, ip, port))

    @staticmethod
    def _find_room(inv: online.Invite) -> tuple[str, int] | None:
        """En otro hilo: por dónde contesta la sala (directa o, si no, por Radmin)."""
        for addr in ((inv.ip, inv.port), online.split_address(inv.backup)):
            if addr and upnp.room_answers(*addr):
                return addr
        return None

    def _found_room(self, addr, g: Game, inv: online.Invite):
        self._join_idle()
        if not addr:
            logs.log.info("Online: la sala del anfitrión no contesta")
            self._show_join("warn", "La sala de tu amigo no contesta. Que compruebe que la tiene "
                                    "<b>abierta</b> y que te ha pasado la <b>última</b> invitación. Si "
                                    "sigue igual, crea tú la sala y que entre él.")
            c = self._context(inv.port)
            self._show_guide("silent" if c.local_ip else "offline", c, guest=True)
            return
        self._enter_room(g, *addr)

    def _show_join(self, kind: str, text: str):
        self.join_info.set_kind(kind)
        self.join_info.set_text(text)
        self.join_info.setVisible(True)
        self.join_steps.setVisible(False)
        self.join_steps_sw.setVisible(False)

    def _join_idle(self):
        self.busy = False
        self.join_btn.setEnabled(bool(self.games))
        self.join_btn.setText("Unirse y jugar")

    def _probed(self, ok: bool, g: Game, ip: str, port: int):
        self._join_idle()
        if not ok:
            res = QMessageBox.question(
                self, "No llego al PC de tu amigo",
                "No consigo conectar con el PC de tu amigo. Revisad:\n\n"
                "• Los dos en la misma red de Radmin, con su nombre en verde.\n"
                "• Que tenga la sala abierta (botón «Crear sala y jugar»).\n"
                "• Que su launcher esté actualizado (v1.3.0 o más).\n\n"
                "¿Abrir Azahar e intentarlo de todas formas?")
            if res != QMessageBox.Yes:
                self._show_join("warn", "No se llega al PC de tu amigo todavía. Cuando lo tengáis, "
                                        "vuelve a pulsar «Unirse y jugar».")
                return
        self._enter_room(g, ip, port)

    def _enter_room(self, g: Game, ip: str, port: int):
        self._show_join("info", "Preparando Azahar…")
        self._azahar_ready(lambda: self._join_enter(g, ip, port), self.join_info)

    def _join_enter(self, g: Game, ip: str, port: int):
        inv = self.pending_invite
        prep = netsetup.prepare_azahar(self.config, ip, port, inv.host if inv else "")
        pwd = self.join_pass.text().strip()
        if pwd:
            QApplication.clipboard().setText(pwd)
        self._show_join("info", "Abriendo Azahar y entrando en la sala. No pulses nada hasta que entre.")
        self._join_ip_used, self._join_port_used = ip, port
        self._joining = g.id
        launched = self._launch(g)

        def enter():
            self._connect_azahar(launched, ip, port, pwd, lambda r: self._guest_connected(r, prep))
        self.guest_again = enter
        enter()

    def _guest_connected(self, result: str, prep: dict):
        if result == "error":
            text = ("Azahar no ha podido entrar en la sala. En su ventana, pulsa <b>Aceptar</b>, "
                    "comprueba la dirección y pulsa <b>Conectar</b>. Si tu amigo tiene el mismo nombre "
                    "que tú, cambiad uno en Ajustes › Online.")
            if not prep.get("name"):
                text = ("Azahar no ha podido entrar. Es la primera vez que lo abres: ciérralo y "
                        "vuelve a pulsar «Unirse y jugar» para que use tu nombre "
                        f"«{prep.get('name_value')}».")
            self._show_join("error", text + by_hand(result, self.join_pass.text().strip()))
            return
        kind, text = CONNECT_RESULT.get(result, CONNECT_RESULT["manual"])
        text = text.replace("{ip}", f"<b>{html.escape(getattr(self, '_join_ip_used', ''))}</b>") \
            .replace("{port}", f"<b>{getattr(self, '_join_port_used', '')}</b>")
        if result == "ok":
            text += where_3ds(self._game(self.join_game))
            self.joined = self._joining
            self._update_stage()
            if prep.get("name") and prep.get("name_value") != netsetup.online_name(self.config):
                text += (f" Sales como <b>{html.escape(prep['name_value'])}</b> porque tu amigo se llama "
                         "igual que tú.")
        self._show_join(kind, text + by_hand(result, self.join_pass.text().strip()))
