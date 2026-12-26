"""Conexión directa contra un router de mentira y contra una «sala» de mentira."""
import re
import socket
import struct
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pokedex import logs, online, upnp

KIND = "urn:schemas-upnp-org:service:WANIPConnection:1"
DESC = f"""<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceList>
<device><serviceList><service><serviceType>{KIND}</serviceType><controlURL>/ctl</controlURL>
</service></serviceList></device></deviceList></device></root>"""


class Router:
    def __init__(self, ip="85.10.20.30", permanent_only=False, busy=(), refuse=False):
        self.ip, self.permanent_only, self.busy, self.refuse = ip, permanent_only, busy, refuse
        self.maps: dict[str, dict] = {}
        router = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, text):
                self.send_response(code)
                self.end_headers()
                self.wfile.write(text.encode())

            def do_GET(self):
                self.reply(200, DESC)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                action = self.headers["SOAPAction"].strip('"').split("#")[1]
                args = dict(re.findall(r"<(New\w+)>([^<]*)</", body))
                code, out = router.do(action, args)
                if code:
                    self.reply(500, f"<e><errorCode>{code}</errorCode></e>")
                else:
                    self.reply(200, "<r>" + "".join(f"<{k}>{v}</{k}>" for k, v in out.items()) + "</r>")
        self.http = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}/desc.xml"

    def do(self, action, a):
        port = a.get("NewExternalPort")
        if action == "GetExternalIPAddress":
            return 0, {"NewExternalIPAddress": self.ip}
        if action == "AddPortMapping":
            if self.refuse:
                return 606, {}
            if port in self.busy:
                return 718, {}
            if self.permanent_only and a["NewLeaseDuration"] != "0":
                return 725, {}
            self.maps[port] = a
            return 0, {}
        if port not in self.maps:
            return 714, {}
        if action == "DeletePortMapping":
            del self.maps[port]
            return 0, {}
        return 0, {"NewInternalClient": self.maps[port]["NewInternalClient"]}


@pytest.fixture
def router(monkeypatch):
    made = []

    def make(**kw):
        r = Router(**kw)
        made.append(r)
        monkeypatch.setattr(upnp, "_search", lambda ips, t: [("192.168.1.50", r.url)])
        return r
    yield make
    for r in made:
        r.http.shutdown()


def test_open_and_close(router):
    r = router()
    m = upnp.open_port(24872, ["192.168.1.50"])
    assert (m.public_ip, m.ext_port) == ("85.10.20.30", 24872)
    rule = r.maps["24872"]
    assert (rule["NewProtocol"], rule["NewInternalClient"], rule["NewLeaseDuration"]) == \
        ("UDP", "192.168.1.50", "7200")
    assert upnp.renew(m) and upnp.close_port(m.to_dict()) and not r.maps
    assert upnp.close_port(m)                       # cerrarlo dos veces no falla


def test_permanent_and_busy(router):
    r = router(permanent_only=True, busy=("24872",))
    m = upnp.open_port(24872, ["192.168.1.50"])
    assert m.ext_port != 24872 and r.maps[str(m.ext_port)]["NewInternalPort"] == "24872"
    r.maps[str(m.ext_port)]["NewInternalClient"] = "192.168.1.77"     # ahora es de otro
    assert not upnp.close_port(m) and r.maps


@pytest.mark.parametrize("ip,refuse,why", [("100.72.1.2", False, "cgnat"), ("192.168.0.5", False, "double"),
                                           ("", False, "refused"), ("85.10.20.30", True, "refused")])
def test_not_possible(router, ip, refuse, why):
    r = router(ip=ip, refuse=refuse)
    with pytest.raises(upnp.UpnpError) as e:
        upnp.open_port(24872, ["192.168.1.50"])
    assert e.value.why == why and not r.maps


def test_look_opens_nothing(router):
    r = router()
    upnp.look(["192.168.1.50"])
    assert not r.maps
    router(ip="100.72.1.2")
    with pytest.raises(upnp.UpnpError) as e:
        upnp.look(["192.168.1.50"])
    assert e.value.why == "cgnat"


def test_no_router(monkeypatch):
    monkeypatch.setattr(upnp, "_search", lambda ips, t: [])
    with pytest.raises(upnp.UpnpError) as e:
        upnp.open_port(24872, [])
    assert e.value.why == "no_router"


def test_room_answers():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(3)
    got = []

    def room():
        data, who = s.recvfrom(100)
        got.append(data)
        s.sendto(struct.pack(">HHBBHHBB", 0x8000, 1, 0x83, 0xFF, 1, 7, 1, 1) + b"\0" * 28, who)
        got.append(s.recvfrom(100)[0])
    t = threading.Thread(target=room)
    t.start()
    assert upnp.room_answers("127.0.0.1", s.getsockname()[1], 2)
    t.join(4)
    assert got[0][4] == 0x82 and got[1][2] & 0x0F == 4       # saluda y cuelga
    s.close()


def test_direct_invite_and_privacy():
    inv = online.Invite("85.10.20.30", 24872, "ab12", "Pokémon X", host="Marcos", direct=True,
                        backup="26.1.2.3:24872")
    assert online.parse_invite(inv.text()) == inv
    assert online.split_address(inv.backup) == ("26.1.2.3", 24872) and not online.split_address("")
    text = logs.anonymize("de 85.10.20.30 y 26.1.2.3 a 192.168.1.5")
    assert "85.10" not in text and "26.1.2.3" not in text and "192.168.1.5" in text


def test_gateway_from_windows_route():
    text = """
Rutas activas:
Destino de red        Máscara de red   Puerta de enlace   Interfaz  Métrica
          0.0.0.0          0.0.0.0         10.8.0.1         10.8.0.2      5
          0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.50     35
          0.0.0.0          0.0.0.0      192.168.1.9     192.168.1.50     90
          0.0.0.0          0.0.0.0         En vínculo     192.168.1.50     1
"""
    assert upnp._gateway_from_route(text, "192.168.1.50") == "192.168.1.1"
    assert upnp._gateway_from_route(text, "192.168.1.51") == ""


def test_public_ip_only_accepts_a_public_address(monkeypatch):
    import io
    for answer, want in ((b"85.10.20.30\n", "85.10.20.30"), (b"<html>portal</html>", None),
                         (b"192.168.1.4", None)):
        monkeypatch.setattr(upnp._opener, "open", lambda url, timeout=0, a=answer: io.BytesIO(a))
        assert upnp.public_ip() == want

    def down(url, timeout=0):
        raise OSError("sin red")
    monkeypatch.setattr(upnp._opener, "open", down)
    assert upnp.public_ip() is None
