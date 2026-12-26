"""Conexión directa: abre el puerto de la sala en el router (UPnP) y lo cierra al terminar.

Se abre un solo puerto UDP, hacia este PC y con caducidad: si el launcher se cierra de golpe, el
router lo quita solo (y, si el router no admite caducidad, se quita al volver a abrir el launcher).
Si el router no tiene UPnP, no lo permite o la IP no es pública (CG-NAT), se lanza UpnpError y el
launcher enseña una guía para arreglarlo (online_guide.py). También vale una regla puesta a mano.
"""
from __future__ import annotations

import ipaddress
import random
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.sax.saxutils import escape

SSDP = ("239.255.255.250", 1900)
TARGETS = ("urn:schemas-upnp-org:device:InternetGatewayDevice:1",
           "urn:schemas-upnp-org:device:InternetGatewayDevice:2")
SERVICES = ("urn:schemas-upnp-org:service:WANIPConnection:2",
            "urn:schemas-upnp-org:service:WANIPConnection:1",
            "urn:schemas-upnp-org:service:WANPPPConnection:1")
LEASE = 7200                     # segundos; mientras la sala está abierta se va renovando
MAX_XML = 256 * 1024
NAME = "PokeLauncher"
IP_SERVICE = "https://checkip.amazonaws.com"
# Sin proxy: el router está en casa
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class UpnpError(Exception):
    """`why`: "no_router", "cgnat", "double" (otro router delante) o "refused"."""

    def __init__(self, why: str, detail: str = ""):
        super().__init__(detail or why)
        self.why = why


class _SoapError(Exception):
    def __init__(self, code: int):
        super().__init__(f"error {code}")
        self.code = code


@dataclass
class Mapping:
    control: str
    service: str
    local_ip: str
    port: int            # puerto de la sala en este PC
    ext_port: int        # puerto en el router
    public_ip: str = ""

    def to_dict(self) -> dict:
        return {"control": self.control, "service": self.service, "local_ip": self.local_ip,
                "port": self.port, "ext_port": self.ext_port}


def _private(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def public(ip: str) -> bool:
    """¿IP pública de verdad? (100.64.x.x y las privadas son de CG-NAT o de otro router)."""
    try:
        return ipaddress.IPv4Address(ip).is_global
    except ValueError:
        return False


def _not_public(ip: str) -> UpnpError:
    """Por qué no vale la IP que dice tener el router."""
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return UpnpError("refused", "el router no da ninguna IP")
    if a in ipaddress.ip_network("100.64.0.0/10"):
        return UpnpError("cgnat", "el router da una IP compartida (CG-NAT)")
    return UpnpError("double", "el router da una IP privada (otro router delante)")


# --- este PC y su router --------------------------------------------------------------------------
def main_ip() -> str | None:
    """La IP con la que este PC sale a Internet (no se envía nada). None si no hay red."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))         # dirección de ejemplo: solo elige el adaptador
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith(("0.", "127.", "169.254.")) else ip


def _gateway_from_route(text: str, local_ip: str) -> str:
    """La puerta de enlace en la salida de «route print» (igual en todos los idiomas)."""
    best = ("", 1 << 30)
    for line in text.splitlines():
        f = line.split()
        if len(f) == 5 and f[0] == f[1] == "0.0.0.0" and f[3] == local_ip and f[4].isdigit() \
                and _private(f[2]) and int(f[4]) < best[1]:
            best = (f[2], int(f[4]))
    return best[0]


def gateway(local_ip: str) -> str:
    """La dirección del router en casa, o "" si no se sabe."""
    try:
        if sys.platform == "win32":
            p = subprocess.run(["route", "print", "-4", "0.0.0.0"], capture_output=True, timeout=5,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            return _gateway_from_route(p.stdout.decode("oem", "replace"), local_ip)
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            f = line.split()
            if f[1] == "00000000":
                ip = socket.inet_ntoa(struct.pack("<I", int(f[2], 16)))
                return ip if _private(ip) else ""
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        pass
    return ""


def public_ip() -> str | None:
    """Tu IP pública según un servicio de Amazon. Solo se pide con la regla del router puesta a mano:
    con UPnP la dice el propio router."""
    try:
        with _opener.open(IP_SERVICE, timeout=6) as r:
            ip = r.read(64).decode("ascii", "replace").strip()
    except (OSError, ValueError):
        return None
    return ip if public(ip) else None


# --- buscar el router -----------------------------------------------------------------------------
def _search(local_ips: list[str], timeout: float) -> list[tuple[str, str]]:
    """[(IP de este PC, URL de descripción del router)]"""
    socks = []
    for ip in local_ips:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((ip, 0))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            for _ in range(2):
                for st in TARGETS:
                    s.sendto((f"M-SEARCH * HTTP/1.1\r\nHOST: {SSDP[0]}:{SSDP[1]}\r\n"
                              f'MAN: "ssdp:discover"\r\nMX: 2\r\nST: {st}\r\n\r\n').encode(), SSDP)
            s.setblocking(False)
            socks.append((ip, s))
        except OSError:
            s.close()
    found: list[tuple[str, str]] = []
    end = time.monotonic() + timeout
    try:
        while socks and time.monotonic() < end:
            time.sleep(0.05)
            for ip, s in socks:
                try:
                    data, (sender, _p) = s.recvfrom(4096)
                except OSError:
                    continue
                m = re.search(rb"^location:\s*(\S+)", data, re.I | re.M)
                url = m.group(1).decode("latin-1") if m else ""
                # Solo vale si la dirección es la del propio aparato que contesta, en la red de casa
                if urlparse(url).hostname == sender and _private(sender) and (ip, url) not in found:
                    found.append((ip, url))
            if found and time.monotonic() > end - timeout + 1.0:
                break
    finally:
        for _ip, s in socks:
            s.close()
    return found


def _service(url: str) -> tuple[str, str] | None:
    """(URL de control, tipo de servicio) del router."""
    try:
        with _opener.open(url, timeout=4) as r:
            root = ET.fromstring(r.read(MAX_XML))
    except (OSError, ET.ParseError, ValueError):
        return None

    def text(node, name):
        return next((c.text or "" for c in node if c.tag.rsplit("}", 1)[-1] == name), "").strip()

    base = text(root, "URLBase") or url
    have = {}
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "service":
            have[text(node, "serviceType")] = text(node, "controlURL")
    for kind in SERVICES:
        if have.get(kind):
            control = urljoin(base, have[kind])
            if urlparse(control).hostname == urlparse(url).hostname:
                return control, kind
    return None


def _soap(control: str, service: str, action: str, args: dict, timeout: float = 5) -> dict:
    body = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in args.items())
    xml = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
           's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
           f'<u:{action} xmlns:u="{service}">{body}</u:{action}></s:Body></s:Envelope>')
    req = urllib.request.Request(control, xml.encode(), {
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{service}#{action}"'})
    try:
        with _opener.open(req, timeout=timeout) as r:
            data = r.read(MAX_XML)
    except urllib.error.HTTPError as e:
        m = re.search(rb"<errorCode>\s*(\d+)", e.read(MAX_XML))
        raise _SoapError(int(m.group(1)) if m else e.code) from e
    try:
        return {n.tag.rsplit("}", 1)[-1]: (n.text or "").strip() for n in ET.fromstring(data).iter()}
    except ET.ParseError:
        return {}


# --- abrir y cerrar ----------------------------------------------------------------------------------
def _add(m: Mapping):
    args = {"NewRemoteHost": "", "NewExternalPort": m.ext_port, "NewProtocol": "UDP",
            "NewInternalPort": m.port, "NewInternalClient": m.local_ip, "NewEnabled": 1,
            "NewPortMappingDescription": NAME, "NewLeaseDuration": LEASE}
    try:
        _soap(m.control, m.service, "AddPortMapping", args)
    except _SoapError as e:
        if e.code not in (725, 402):        # solo admite reglas sin caducidad
            raise
        _soap(m.control, m.service, "AddPortMapping", {**args, "NewLeaseDuration": 0})


def open_port(port: int, local_ips: list[str], timeout: float = 3.0) -> Mapping:
    """Abre el puerto UDP en el router y devuelve cómo ha quedado (con la IP pública)."""
    error = UpnpError("no_router")
    for local_ip, url in _search([ip for ip in local_ips if _private(ip)], timeout):
        found = _service(url)
        if not found:
            continue
        control, service = found
        try:
            ip = _soap(control, service, "GetExternalIPAddress", {}).get("NewExternalIPAddress", "")
            if not public(ip):
                error = _not_public(ip)
                continue
            for ext in [port] + random.sample(range(20000, 60000), 3):
                m = Mapping(control, service, local_ip, port, ext, ip)
                try:
                    _add(m)
                    return m
                except _SoapError as e:
                    error = UpnpError("refused", str(e))
                    if e.code != 718:       # 718: ese puerto ya lo usa otro aparato
                        break
        except (_SoapError, OSError, ValueError) as e:
            error = UpnpError("refused", str(e))
    raise error


def look(local_ips: list[str], timeout: float = 3.0):
    """¿Se podría abrir la sala? Solo pregunta al router: no abre nada. UpnpError si no."""
    error = UpnpError("no_router")
    for _ip, url in _search([ip for ip in local_ips if _private(ip)], timeout):
        found = _service(url)
        if not found:
            continue
        try:
            ip = _soap(*found, "GetExternalIPAddress", {}).get("NewExternalIPAddress", "")
        except (_SoapError, OSError, ValueError) as e:
            error = UpnpError("refused", str(e))
            continue
        if public(ip):
            return
        error = _not_public(ip)
    raise error


def renew(m: Mapping) -> bool:
    try:
        _add(m)
        return True
    except (_SoapError, OSError):
        return False


def close_port(m: Mapping | dict, timeout: float = 3) -> bool:
    if isinstance(m, dict):
        try:
            m = Mapping(**m)
        except TypeError:
            return False
        if not _private(urlparse(m.control).hostname or ""):
            return False
    try:
        # Solo se quita si sigue siendo la nuestra
        now = _soap(m.control, m.service, "GetSpecificPortMappingEntry",
                    {"NewRemoteHost": "", "NewExternalPort": m.ext_port, "NewProtocol": "UDP"}, timeout)
        if now.get("NewInternalClient", m.local_ip) != m.local_ip:
            return False
    except _SoapError as e:
        if e.code == 714:                   # ya no existe
            return True
    except OSError:
        return False
    try:
        _soap(m.control, m.service, "DeletePortMapping",
              {"NewRemoteHost": "", "NewExternalPort": m.ext_port, "NewProtocol": "UDP"}, timeout)
        return True
    except _SoapError as e:
        return e.code == 714
    except OSError:
        return False


# --- ¿contesta la sala? --------------------------------------------------------------------------------
def room_answers(ip: str, port: int, timeout: float = 5.0) -> bool:
    """Llama a la puerta de la sala (saludo de ENet, el protocolo de Azahar) y cuelga."""
    cid = random.getrandbits(32)
    hello = struct.pack(">HH", 0x8FFF, 0) + struct.pack(
        ">BBHHBBIIIIIIIIII", 0x82, 0xFF, 1, 0, 0xFF, 0xFF, 1392, 65536, 1, 0, 0, 5000, 2, 2, cid, 0)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        end = time.monotonic() + timeout
        try:
            s.connect((ip, port))
            while time.monotonic() < end:
                s.send(hello)
                s.settimeout(1.0)
                try:
                    data = s.recv(2048)
                except socket.timeout:
                    continue
                except OSError:             # Windows: «puerto cerrado» llega como error
                    time.sleep(0.3)
                    continue
                if len(data) < 4:
                    continue
                at = 4 if data[0] & 0x80 else 2
                if len(data) >= at + 8 and data[at] & 0x0F == 3:        # aceptado: se cuelga
                    peer, _in, out = struct.unpack_from(">HBB", data, at + 4)
                    s.send(struct.pack(">HBBHI", peer | (out & 3) << 12, 0x44, 0xFF, 0, 0))
                return True
        except OSError:
            pass
    return False
