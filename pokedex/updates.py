"""Actualizaciones desde las Releases de GitHub.

Cada release lleva dos zips:
- `PokeLauncher-vX.Y.Z-portable-win64.zip`: todo (Python, emuladores...). Trae `runtime.json`
  con la huella de Python y los emuladores que lleva.
- `PokeLauncher-vX.Y.Z-actualizacion.zip`: solo el código, con `update.json` que dice qué
  huella necesita.

Si la huella de tu copia coincide con la de la versión nueva, basta el zip pequeño. Si no
(la versión nueva cambia los emuladores o Python), se usa el completo. En los dos casos se
aplica solo, con el launcher cerrado, y nunca se tocan data/, ROMs/, herramientas/, las
partidas ni la configuración de los emuladores.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import __version__, logs
from .config import APP_DIR, DATA_DIR, Config

DEFAULT_REPO = "vprxject/pokelauncher"
API = "https://api.github.com/repos/{repo}/releases/latest"
FULL_RE = re.compile(r"portable-win64\.zip$", re.I)
# El zip pequeño lleva en el nombre la huella que necesita: …-actualizacion-r1a2b3c4d.zip
CODE_RE = re.compile(r"actualizacion(?:-r([0-9a-f]+))?\.zip$", re.I)
UA = f"PokeLauncher/{__version__}"


@dataclass
class Asset:
    name: str
    size: int
    url: str                 # API
    digest: str = ""         # "sha256:…" si GitHub lo da


@dataclass
class Release:
    version: str
    tag: str
    notes: str
    page: str
    full: Asset | None
    code: Asset | None


def vtuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def newer(remote: str, local: str = __version__) -> bool:
    return vtuple(remote) > vtuple(local)


def portable() -> bool:
    """Solo se actualiza sola la versión portable (desde el código se usa git)."""
    return (APP_DIR / "python" / "pythonw.exe").exists() or (APP_DIR / "runtime.json").exists()


def local_runtime() -> str:
    try:
        return json.loads((APP_DIR / "runtime.json").read_text(encoding="utf-8")).get("runtime", "")
    except (OSError, ValueError):
        return ""


# --- GitHub --------------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _request(url: str, accept: str = "application/vnd.github+json"):
    return urllib.request.Request(url, headers={"Accept": accept, "User-Agent": UA,
                                                "X-GitHub-Api-Version": "2022-11-28"})


def _ctx():
    return ssl.create_default_context()


def check(config: Config, timeout: float = 8) -> Release | None:
    """La última release, o None si no hay. Lanza RuntimeError con un mensaje claro."""
    repo = (config.data.get("update_repo") or DEFAULT_REPO).strip()
    try:
        with urllib.request.urlopen(_request(API.format(repo=repo)), timeout=timeout,
                                    context=_ctx()) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError("No encuentro ninguna versión publicada. Revisa el "
                               "repositorio en Ajustes › Actualizaciones.") from None
        if e.code in (403, 429):
            raise RuntimeError("GitHub ha recibido demasiadas consultas desde tu conexión. "
                               "Prueba dentro de una hora.") from None
        raise RuntimeError(f"GitHub ha respondido con un error ({e.code}).") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError("No hay conexión con GitHub.") from e
    assets = [Asset(a["name"], a.get("size", 0), a["url"], a.get("digest") or "")
              for a in data.get("assets", [])]
    tag = data.get("tag_name", "")
    return Release(tag.lstrip("vV"), tag, data.get("body") or "", data.get("html_url", ""),
                   next((a for a in assets if FULL_RE.search(a.name)), None),
                   next((a for a in assets if CODE_RE.search(a.name)), None))


def download(asset: Asset, dest: Path, progress=None) -> Path:
    """Descarga un asset (GitHub redirige a un enlace temporal)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=_ctx()))
    req = _request(asset.url, "application/octet-stream")
    try:
        resp = opener.open(req, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            raise RuntimeError(f"No se pudo descargar ({e.code}).") from None
        loc = e.headers.get("Location")
        resp = urllib.request.urlopen(urllib.request.Request(loc, headers={"User-Agent": UA}),
                                      timeout=30, context=_ctx())
    total = int(resp.headers.get("Content-Length") or asset.size or 0)
    sha = hashlib.sha256()
    done = 0
    tmp = dest.with_suffix(dest.suffix + ".part")
    with resp, open(tmp, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            sha.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if asset.digest.startswith("sha256:") and sha.hexdigest() != asset.digest[7:].lower():
        tmp.unlink(missing_ok=True)
        raise RuntimeError("La descarga ha llegado dañada (no coincide la huella). Inténtalo "
                           "otra vez.")
    tmp.replace(dest)
    return dest


# --- preparar y aplicar ----------------------------------------------------------------------
def choose(release: Release, runtime: str | None = None) -> tuple[Asset | None, str]:
    """Qué zip hace falta: el pequeño ('code') si tu copia ya tiene los mismos emuladores y
    Python que la versión nueva; si no, el completo ('full')."""
    runtime = local_runtime() if runtime is None else runtime
    if release.code:
        m = CODE_RE.search(release.code.name)
        if m and m.group(1) and runtime and m.group(1).lower() == runtime.lower():
            return release.code, "code"
    if release.full:
        return release.full, "full"
    return None, ""


def extract(zip_path: Path, version: str) -> tuple[Path, dict]:
    """Descomprime en data/tmp y comprueba que es una actualización de PokeLauncher."""
    work = DATA_DIR / "tmp" / f"update-{uuid.uuid4().hex[:8]}"
    work.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zip_path) as z:
            if z.testzip() is not None:
                raise RuntimeError("El zip está dañado.")
            for m in z.infolist():
                if not (work / m.filename).resolve().is_relative_to(work.resolve()):
                    raise RuntimeError("El zip tiene rutas no válidas.")
            z.extractall(work)
        root = work / "PokeLauncher"
        if not (root / "main.py").exists() or not (root / "pokedex").is_dir():
            raise RuntimeError("El zip no es de PokeLauncher.")
        meta = {}
        for name in ("update.json", "runtime.json"):
            if (root / name).exists():
                meta = json.loads((root / name).read_text(encoding="utf-8"))
                break
        got = meta.get("version", "")
        if got and vtuple(got) != vtuple(version):
            raise RuntimeError(f"El zip es de la versión {got}, no de la {version}.")
        meta["kind"] = "full" if (root / "python").is_dir() else "code"
        return root, meta
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def _runner_python(kind: str) -> Path:
    """Python con el que se aplica. Para una actualización completa se usa una copia mínima,
    porque la carpeta python/ también se reemplaza y no puede estar en uso."""
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    if kind != "full" or not (APP_DIR / "python").is_dir():
        return pyw
    tmp = DATA_DIR / "tmp" / "py-actualizador"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for f in (APP_DIR / "python").iterdir():
        if f.is_file():
            shutil.copy2(f, tmp / f.name)
    return tmp / pyw.name


def launch_apply(src_root: Path, kind: str, version: str, pid: int) -> None:
    """Arranca el aplicador (que espera a que se cierre el launcher) y vuelve."""
    script = DATA_DIR / "tmp" / "aplicar_actualizacion.py"
    shutil.copy2(Path(__file__).with_name("update_apply.py"), script)
    py = _runner_python(kind)
    args = [str(py), str(script), "--pid", str(pid), "--src", str(src_root),
            "--dst", str(APP_DIR), "--kind", kind, "--version", version,
            "--old", __version__]
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    logs.log.info("Actualización: aplicando v%s (%s)", version, kind)
    subprocess.Popen(args, cwd=str(DATA_DIR), creationflags=flags, close_fds=True)


def cleanup_old():
    """Restos de actualizaciones anteriores (se llama al arrancar)."""
    tmp = DATA_DIR / "tmp"
    if not tmp.is_dir():
        return
    for p in tmp.iterdir():
        if p.name.startswith(("update-", "py-actualizador", "PokeLauncher-v")):
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
