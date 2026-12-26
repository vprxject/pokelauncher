"""Pruebas de las actualizaciones (sin GitHub: servidor local y carpetas de mentira)."""
import hashlib
import http.server
import json
import threading
import zipfile

import pytest

from pokedex import update_apply, updates


def rel(code_name="PokeLauncher-v1.5.0-actualizacion-rabc123.zip"):
    return updates.Release("1.5.0", "v1.5.0", "", "",
                           updates.Asset("PokeLauncher-v1.5.0-portable-win64.zip", 280 << 20, "f"),
                           updates.Asset(code_name, 2 << 20, "c") if code_name else None)


def test_versions_and_choice():
    assert updates.newer("1.10.0", "1.9.3") and not updates.newer("v1.4.0", "1.4.0")
    assert updates.choose(rel(), "abc123")[1] == "code"
    assert updates.choose(rel(), "zzz")[1] == "full"          # cambian emuladores
    assert updates.choose(rel(), "")[1] == "full"             # copia sin huella (antigua)
    assert updates.choose(rel(None), "abc123")[1] == "full"


def make_app(root, version, extra=True):
    (root / "pokedex").mkdir(parents=True)
    (root / "pokedex" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    (root / "main.py").write_text("print('hola')\n")
    if extra:
        (root / "pokedex" / "viejo.py").write_text("x = 1\n")
    return root


def test_apply_code_keeps_user_data(tmp_path):
    dst = make_app(tmp_path / "app", "1.4.0")
    (dst / "data").mkdir()
    (dst / "data" / "config.json").write_text("{}")
    (dst / "emuladores" / "Azahar" / "user").mkdir(parents=True)
    (dst / "emuladores" / "Azahar" / "user" / "partida.bin").write_text("mía")
    src = make_app(tmp_path / "new" / "PokeLauncher", "1.5.0", extra=False)
    (src / "update.json").write_text("{}")
    (src / "emuladores" / "Azahar").mkdir(parents=True)          # en code no se aplica
    (src / "emuladores" / "Azahar" / "azahar.exe").write_text("nuevo")
    changed = update_apply.apply(src, dst, "code")
    assert "pokedex" in changed and "emuladores" not in changed
    assert '1.5.0' in (dst / "pokedex" / "__init__.py").read_text()
    assert not (dst / "pokedex" / "viejo.py").exists()            # carpeta sustituida entera
    assert (dst / "data" / "config.json").exists()
    assert not (dst / "update.json").exists()
    assert not (dst / "emuladores" / "Azahar" / "azahar.exe").exists()


def test_apply_full_merges_emulators(tmp_path):
    dst = make_app(tmp_path / "app", "1.4.0")
    (dst / "python").mkdir()
    (dst / "python" / "viejo.dll").write_text("x")
    (dst / "emuladores" / "Azahar" / "user").mkdir(parents=True)
    (dst / "emuladores" / "Azahar" / "user" / "partida.bin").write_text("mía")
    (dst / "emuladores" / "Azahar" / "azahar.exe").write_text("viejo")
    src = make_app(tmp_path / "new" / "PokeLauncher", "1.5.0", extra=False)
    (src / "python").mkdir()
    (src / "python" / "python312.dll").write_text("nuevo")
    (src / "emuladores" / "Azahar").mkdir(parents=True)
    (src / "emuladores" / "Azahar" / "azahar.exe").write_text("nuevo")
    (src / "runtime.json").write_text('{"runtime": "r2"}')
    update_apply.apply(src, dst, "full")
    assert (dst / "emuladores" / "Azahar" / "azahar.exe").read_text() == "nuevo"
    assert (dst / "emuladores" / "Azahar" / "user" / "partida.bin").read_text() == "mía"
    assert not (dst / "python" / "viejo.dll").exists()
    assert (dst / "runtime.json").exists()


def test_apply_rolls_back(tmp_path, monkeypatch):
    dst = make_app(tmp_path / "app", "1.4.0")
    src = make_app(tmp_path / "new" / "PokeLauncher", "1.5.0", extra=False)
    (src / "zzz.txt").write_text("x")
    real = update_apply.shutil.copy2

    def boom(a, b, *k, **kw):
        if str(a).endswith("zzz.txt"):
            raise OSError("disco lleno")
        return real(a, b, *k, **kw)
    monkeypatch.setattr(update_apply.shutil, "copy2", boom)
    with pytest.raises(OSError):
        update_apply.apply(src, dst, "code")
    assert '1.4.0' in (dst / "pokedex" / "__init__.py").read_text()
    assert (dst / "pokedex" / "viejo.py").exists()


def test_apply_main_writes_result(tmp_path):
    dst = make_app(tmp_path / "app", "1.4.0")
    src = make_app(tmp_path / "new" / "PokeLauncher", "1.5.0", extra=False)
    code = update_apply.main(["--pid", "999999", "--src", str(src), "--dst", str(dst),
                              "--kind", "code", "--version", "1.5.0", "--old", "1.4.0",
                              "--no-relaunch"])
    r = json.loads((dst / "data" / "tmp" / "actualizado.json").read_text(encoding="utf-8"))
    assert code == 0 and r["ok"] and r["to"] == "1.5.0"
    assert (dst / "data" / "logs" / "actualizacion.log").exists()


def test_extract_checks_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "DATA_DIR", tmp_path / "data")
    good = tmp_path / "ok.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("PokeLauncher/main.py", "")
        z.writestr("PokeLauncher/pokedex/__init__.py", "")
        z.writestr("PokeLauncher/update.json", json.dumps({"version": "1.5.0"}))
    root, meta = updates.extract(good, "1.5.0")
    assert root.name == "PokeLauncher" and meta["kind"] == "code"
    with pytest.raises(RuntimeError):
        updates.extract(good, "1.6.0")
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("otra/cosa.txt", "")
    with pytest.raises(RuntimeError):
        updates.extract(bad, "1.5.0")


@pytest.fixture
def server(tmp_path):
    payload = b"zipzip" * 50000

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/asset":
                # Como GitHub: redirige a un enlace temporal
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/blob")
                self.end_headers()
            elif self.path == "/blob":
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, payload
    srv.shutdown()


def test_download_redirect_and_digest(tmp_path, server):
    srv, payload = server
    url = f"http://127.0.0.1:{srv.server_port}/asset"
    seen = []
    good = updates.Asset("x.zip", len(payload), url, "sha256:" + hashlib.sha256(payload).hexdigest())
    out = updates.download(good, tmp_path / "x.zip", lambda d, t: seen.append(d))
    assert out.read_bytes() == payload and seen[-1] == len(payload)
    bad = updates.Asset("y.zip", len(payload), url, "sha256:" + "0" * 64)
    with pytest.raises(RuntimeError):
        updates.download(bad, tmp_path / "y.zip")
    assert not (tmp_path / "y.zip").exists()
