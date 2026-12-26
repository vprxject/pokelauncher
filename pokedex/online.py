"""Combates online: 3DS con las salas de Azahar y Switch con el multijugador de Ryujinx.

Azahar emula la conexión inalámbrica local de la 3DS a través de Internet: cada
jugador entra en una «sala» (un servidor pequeño, azahar-room.exe) y el juego cree
que el otro está al lado. En Pokémon X/Y/ROZA/SL se combate e intercambia desde
el menú de juego local de siempre.

Para jugar con alguien de otra casa hay dos vías, y elige quien crea la sala: la automática
(bridge.py), que no toca el router, o Radmin VPN, con los dos en la misma red (IP 26.x.x.x).
También se puede abrir el puerto en el router (upnp.py), en «Opciones de la sala».
"""
from __future__ import annotations

import base64
import re
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import Config, expand
from .graphics import set_values

DEFAULT_PORT = 24872
RADMIN_PREFIX = "26."
RADMIN_GUI = Path(r"C:\Program Files (x86)\Radmin VPN\RvRvpnGui.exe")
INVITE_PREFIX = "PKDX"
TUNNEL_RE = re.compile(r"[0-9a-f]{64}@https://[A-Za-z0-9.\-]+(?::\d{1,5})?/?")


@dataclass
class Invite:
    ip: str
    port: int = DEFAULT_PORT
    password: str = ""
    game: str = ""
    net: str = ""          # red de Radmin del anfitrión (para unirse a ella)
    net_pass: str = ""
    host: str = ""         # nombre del anfitrión en la sala
    direct: bool = False   # la IP es la pública del anfitrión (sin Radmin)
    backup: str = ""       # «ip:puerto» de Radmin, por si la directa falla
    tunnel: str = ""       # conexión automática: «id@servidor» (no lleva ninguna IP)

    def code(self) -> str:
        fields = [self.ip, str(self.port), self.password, self.game, self.net, self.net_pass,
                  self.host]
        if self.tunnel:
            fields += ["i", self.tunnel]
        elif self.direct:
            fields += ["d", self.backup]
        raw = "|".join(f.replace("\\", "\\\\").replace("|", "\\|") for f in fields).encode("utf-8")
        return f"{INVITE_PREFIX}-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def text(self) -> str:
        lines = ["⚔️ ¡Combate Pokémon en Azahar!",
                 f"Juego: {self.game}" if self.game else "",
                 (f"Red de Radmin: {self.net}" + (f"  ·  contraseña: {self.net_pass}"
                                                  if self.net_pass else "")) if self.net else "",
                 "" if self.tunnel else f"Solo con Azahar: IP {self.ip}  ·  Puerto {self.port}"
                 + (f"  ·  Contraseña {self.password}" if self.password else ""),
                 "Pega este código en PokeLauncher › Combate online › Unirse:",
                 self.code()]
        return "\n".join(l for l in lines if l)


# --- Switch: multijugador propio de Ryujinx, sin Radmin -------------------------------------------
SWITCH_PREFIX = "PKSW"
SWITCH_GROUPS = [("letsgopikachu", "letsgoeevee"), ("sword", "shield"),
                 ("brilliantdiamond", "shiningpearl"), ("legendsarceus",), ("scarlet", "violet")]


def new_passphrase() -> str:
    return "Ryujinx-" + secrets.token_hex(4)        # el formato que exige Ryujinx


def compatible(key_a: str, key_b: str) -> bool:
    return any(key_a in g and key_b in g for g in SWITCH_GROUPS)


@dataclass
class SwitchInvite:
    passphrase: str
    key: str = ""          # juego del catálogo («shield»)
    game: str = ""
    version: str = ""      # versión de la actualización del anfitrión
    seed: str = ""         # semilla si juega a una versión random
    host: str = ""

    def code(self) -> str:
        fields = [self.passphrase, self.key, self.game, self.version, self.seed, self.host]
        raw = "|".join(f.replace("\\", "\\\\").replace("|", "\\|") for f in fields).encode("utf-8")
        return f"{SWITCH_PREFIX}-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def text(self) -> str:
        return "\n".join(["⚔️ ¡Combate Pokémon en Switch!",
                          f"Juego: {self.game}" + (" (random)" if self.seed else ""),
                          "Pega este código en PokeLauncher › Combate online › Unirse:",
                          self.code()])


def parse_switch_invite(text: str) -> SwitchInvite | None:
    m = re.search(rf"{SWITCH_PREFIX}-([A-Za-z0-9_\-]+)", text)
    if not m:
        return None
    b = m.group(1)
    try:
        parts = _split_fields(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    inv = SwitchInvite(*(parts + [""] * 6)[:6])
    return inv if re.fullmatch(r"Ryujinx-[0-9a-f]{8}", inv.passphrase) else None


def _split_fields(raw: str) -> list[str]:
    """Separa por «|» respetando los escapados con «\\»."""
    parts, cur, esc = [], [], False
    for ch in raw:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == "|":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def parse_invite(text: str) -> Invite | None:
    """Acepta el código PKDX-… o un texto con «IP: x  Puerto: y  Contraseña: z»."""
    text = text.strip()
    m = re.search(rf"{INVITE_PREFIX}-([A-Za-z0-9_\-]+)", text)
    if m:
        b = m.group(1)
        try:
            raw = base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8")
            parts = _split_fields(raw)
            ip, port, password, game, net, net_pass, host, kind, backup = (parts + [""] * 9)[:9]
            if kind == "i":
                return Invite("", DEFAULT_PORT, password, game, host=host, tunnel=backup) \
                    if TUNNEL_RE.fullmatch(backup) else None
            if valid_ip(ip):
                return Invite(ip, int(port or DEFAULT_PORT), password, game, net, net_pass, host,
                              kind == "d", backup)
        except (ValueError, UnicodeDecodeError):
            pass
    ip = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", text)
    if not ip or not valid_ip(ip.group(1)):
        return None
    port = re.search(r"(?:puerto|port)\D{0,3}(\d{2,5})", text, re.I) or \
        re.search(rf"{re.escape(ip.group(1))}:(\d{{2,5}})", text)
    pwd = re.search(r"(?:contrase(?:ñ|n)a|password)\s*:\s*(\S+)", text, re.I)
    return Invite(ip.group(1), int(port.group(1)) if port else DEFAULT_PORT,
                  pwd.group(1) if pwd else "")


def split_address(text: str) -> tuple[str, int] | None:
    ip, _, port = text.partition(":")
    return (ip, int(port)) if valid_ip(ip) and port.isdigit() and 0 < int(port) < 65536 else None


def valid_ip(ip: str) -> bool:
    parts = ip.split(".")
    return len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts)


def local_ips() -> list[tuple[str, str]]:
    """[(nombre del adaptador, IPv4)] sin loopback."""
    from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
    out = []
    for iface in QNetworkInterface.allInterfaces():
        flags = iface.flags()
        if not (flags & QNetworkInterface.IsUp) or flags & QNetworkInterface.IsLoopBack:
            continue
        for entry in iface.addressEntries():
            addr = entry.ip()
            if addr.protocol() == QAbstractSocket.IPv4Protocol:
                out.append((iface.humanReadableName(), addr.toString()))
    return out


def radmin_ip(ips: list[tuple[str, str]] | None = None) -> str | None:
    ips = local_ips() if ips is None else ips
    for name, ip in ips:
        if ip.startswith(RADMIN_PREFIX) or "radmin" in name.lower():
            return ip
    return None


# --- Azahar --------------------------------------------------------------------

def azahar_dir(config: Config) -> Path | None:
    exe = config.emulator("3ds").get("path")
    return expand(exe).parent if exe else None


def room_exe(config: Config) -> Path | None:
    folder = azahar_dir(config)
    if not folder:
        return None
    name = "azahar-room.exe" if sys.platform == "win32" else "azahar-room"
    exe = folder / name
    return exe if exe.exists() else None


def room_args(name: str, port: int, password: str, game_title: str, title_id: str | None,
              max_members: int, log_file: Path, ban_file: Path) -> list[str]:
    args = ["--room-name", name, "--port", str(port), "--max_members", str(max_members),
            "--preferred-app", game_title or "Pokémon",
            "--log-file", str(log_file), "--ban-list-file", str(ban_file)]
    if title_id:
        args += ["--preferred-app-id", title_id]
    if password:
        args += ["--password", password]
    return args


def prefill_direct_connect(config: Config, ip: str, port: int) -> bool:
    """Deja la IP y el puerto escritos en «Multijugador › Conectar a sala» de Azahar."""
    user_dir = config["azahar_user_dir"]
    if not user_dir:
        return False
    ini = expand(user_dir) / "config" / "qt-config.ini"
    if not ini.exists():
        return False
    # En el qt-config.ini de Azahar estas claves cuelgan de [UI] como «Multiplayer\\ip»
    return set_values(ini, "UI", {
        "Multiplayer\\ip\\default": "false", "Multiplayer\\ip": ip,
        "Multiplayer\\port\\default": "false", "Multiplayer\\port": str(port),
    })
