"""Archivos .cia de 3DS: leerlos, descifrarlos (con la herramienta que pongas tú) e
instalarlos en Azahar.

Azahar no arranca un .cia: hay que instalarlo, y solo acepta los que están descifrados.
Para los cifrados hace falta un desencriptador, que NO viene con PokeLauncher ni se enlaza
(lleva dentro las claves de la consola): quien ya tenga uno lo elige y el launcher lo llama.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import logs
from .config import APP_DIR, DATA_DIR, Config, expand

IS_WIN = sys.platform == "win32"
DEFAULT_DIR = APP_DIR / "herramientas" / "CIA Decryptor"
TOOL_FILES = ("bin/decrypt.exe", "bin/makerom.exe", "bin/ctrtool.exe")

KINDS = {
    0x00040000: "game",
    0x0004000E: "update",
    0x0004008C: "dlc",
    0x00040002: "demo",
}
KIND_NAMES = {"game": "juego", "update": "actualización", "dlc": "DLC", "demo": "demo",
              "other": "otro"}
# Códigos de salida de «azahar -i» (estado + 2)
INSTALL_ERRORS = {
    3: "Azahar no ha podido abrir el archivo.",
    4: "No se encuentra el archivo.",
    5: "La instalación se ha cortado (¿falta espacio en el disco?).",
    6: "El .cia no es válido o está dañado.",
    7: "El .cia sigue cifrado.",
    8: "Azahar no puede comprobar este paquete.",
}
# Firma del TMD -> (tamaño de la firma, relleno)
_SIG = {0x10000: (0x200, 0x3C), 0x10001: (0x100, 0x3C), 0x10002: (0x3C, 0x40),
        0x10003: (0x200, 0x3C), 0x10004: (0x100, 0x3C), 0x10005: (0x3C, 0x40)}


@dataclass
class CiaInfo:
    path: Path
    title_id: str          # 16 hex en mayúsculas
    version: int
    kind: str              # game / update / dlc / demo / other
    encrypted: bool
    size: int

    @property
    def low(self) -> str:
        """Parte baja del Title ID: la comparten el juego, su actualización y sus DLC."""
        return self.title_id[8:]

    @property
    def version_text(self) -> str:
        v = self.version
        return f"v{v >> 10}.{(v >> 4) & 0x3F}.{v & 0xF}"


def _align(n: int, to: int = 64) -> int:
    return (n + to - 1) // to * to


def read_cia(path: Path) -> CiaInfo | None:
    """Lee la cabecera y el TMD de un .cia (no hace falta descifrar nada para esto)."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x20)
            if len(head) < 0x20:
                return None
            hdr_size, _type, _ver, cert, ticket, tmd_size = struct.unpack_from("<IHHIII", head)
            content_size = struct.unpack_from("<Q", head, 0x18)[0]
            if hdr_size != 0x2020 or not 0 < tmd_size < 0x100000:
                return None
            tmd_off = _align(hdr_size) + _align(cert) + _align(ticket)
            content_off = tmd_off + _align(tmd_size)
            f.seek(tmd_off)
            tmd = f.read(tmd_size)
            sig = _SIG.get(struct.unpack_from(">I", tmd, 0)[0])
            if not sig:
                return None
            h = 4 + sig[0] + sig[1]
            if len(tmd) < h + 0xC4 + 0x900:
                return None
            title_id = struct.unpack_from(">Q", tmd, h + 0x4C)[0]
            version, count = struct.unpack_from(">HH", tmd, h + 0x9C)
            chunks = h + 0xC4 + 0x900
            encrypted = False
            for i in range(count):
                off = chunks + i * 0x30
                if off + 0x30 > len(tmd):
                    break
                _cid, _idx, ctype = struct.unpack_from(">IHH", tmd, off)
                if ctype & 0x1:
                    encrypted = True
            if not encrypted and content_size >= 0x200:
                # El contenedor puede venir sin cifrar y el NCCH de dentro sí
                f.seek(content_off)
                ncch = f.read(0x200)
                if ncch[0x100:0x104] == b"NCCH" and not ncch[0x18F] & 0x4:
                    encrypted = True
            size = path.stat().st_size
    except (OSError, struct.error, IndexError):
        return None
    tid = f"{title_id:016X}"
    return CiaInfo(path, tid, version, KINDS.get(title_id >> 32, "other"), encrypted, size)


def find_cias(roms_dir: str | Path | None) -> list[CiaInfo]:
    root = expand(str(roms_dir)) if roms_dir else None
    if not root or not root.is_dir():
        return []
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() == ".cia":
            info = read_cia(p)
            if info:
                out.append(info)
    return out


def related(main: CiaInfo, cias: list[CiaInfo]) -> list[CiaInfo]:
    """Actualización y DLC del mismo juego que estén en la carpeta de ROMs."""
    extras = [c for c in cias if c.low == main.low and c.kind in ("update", "dlc")]
    # De cada cosa, la versión más nueva
    best: dict[str, CiaInfo] = {}
    for c in extras:
        if c.title_id not in best or c.version > best[c.title_id].version:
            best[c.title_id] = c
    return sorted(best.values(), key=lambda c: c.kind != "update")


# --- qué hay instalado en Azahar ------------------------------------------------------------
def installed(user_dir: str | Path | None, title_id: str) -> bool:
    if not user_dir:
        return False
    base = expand(str(user_dir)) / "sdmc" / "Nintendo 3DS"
    high, low = title_id[:8].lower(), title_id[8:].lower()
    return any(d.is_dir() and any(d.glob("*.app"))
               for d in base.glob(f"*/*/title/{high}/{low}/content"))


# --- desencriptador -------------------------------------------------------------------------
def tool_ok(folder: Path | None) -> bool:
    return bool(folder) and folder.is_dir() and all((folder / f).is_file() for f in TOOL_FILES) \
        and bool(_bat(folder))


def _bat(folder: Path) -> Path | None:
    bats = sorted(folder.glob("*Decryptor*.bat")) or sorted(folder.glob("*.bat"))
    return bats[0] if bats else None


def decryptor_dir(config: Config) -> Path | None:
    """La carpeta del desencriptador: la de Ajustes o, si no, la de «herramientas»."""
    for cand in (config.data.get("cia_decryptor", ""), str(DEFAULT_DIR)):
        if not cand:
            continue
        p = expand(cand)
        if tool_ok(p):
            return p
        # Aceptar también la carpeta de encima (al descomprimir suele quedar una más)
        if p.is_dir():
            for sub in sorted(p.iterdir()):
                if sub.is_dir() and tool_ok(sub):
                    return sub
    return None


def import_decryptor(source: Path) -> Path:
    """Copia la herramienta (zip o carpeta) a herramientas/CIA Decryptor. Devuelve su carpeta."""
    source = Path(source)
    tmp = DEFAULT_DIR.with_name(DEFAULT_DIR.name + ".nuevo")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        if source.is_file() and zipfile.is_zipfile(source):
            with zipfile.ZipFile(source) as z:
                for member in z.infolist():
                    target = (tmp / member.filename).resolve()
                    if not target.is_relative_to(tmp.resolve()):   # rutas raras en el zip
                        raise ValueError("El zip tiene rutas no válidas.")
                z.extractall(tmp)
        elif source.is_dir():
            shutil.copytree(source, tmp, dirs_exist_ok=True)
        else:
            raise ValueError("Elige el .zip que has descargado o la carpeta descomprimida.")
        found = tmp if tool_ok(tmp) else next(
            (d for d in sorted(tmp.rglob("*")) if d.is_dir() and tool_ok(d)), None)
        if not found:
            raise ValueError("No parece el desencriptador: falta la carpeta bin con decrypt.exe, "
                             "makerom.exe y ctrtool.exe, o el archivo .bat.")
        shutil.rmtree(DEFAULT_DIR, ignore_errors=True)
        shutil.move(str(found), str(DEFAULT_DIR))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    logs.log.info("CIA: desencriptador importado en %s", DEFAULT_DIR)
    return DEFAULT_DIR


def _flags() -> int:
    return subprocess.CREATE_NO_WINDOW if IS_WIN else 0


def decrypt(info: CiaInfo, tool: Path, timeout: int = 3600) -> tuple[Path, Path]:
    """Descifra un .cia con la herramienta en una carpeta temporal.

    Devuelve (cia descifrado, carpeta temporal); la carpeta se borra con `cleanup`.
    El archivo original no se toca: se enlaza (o se copia) con un nombre sencillo, porque el
    .bat se lía con tildes y paréntesis.
    """
    work = DATA_DIR / "tmp" / f"cia-{uuid.uuid4().hex[:8]}"
    (work / "bin").mkdir(parents=True)
    try:
        shutil.copytree(tool / "bin", work / "bin", dirs_exist_ok=True)
        bat = _bat(tool)
        shutil.copy2(bat, work / "descifrar.bat")
        entrada = work / "entrada.cia"
        try:
            os.link(info.path, entrada)
        except OSError:
            shutil.copy2(info.path, entrada)
        logs.log.info("CIA: descifrando %s (%s)", info.path.name, info.title_id)
        cmd = ["cmd.exe", "/d", "/c", "descifrar.bat"] if IS_WIN else ["sh", "descifrar.bat"]
        p = subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, creationflags=_flags())
        out = sorted(work.glob("*-decrypted.cia"))
        if not out:
            log = work / "log" / "programlog.txt"
            detail = ""
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                detail = "\n".join(l for l in lines if "[!]" in l)[-600:]
            logs.log.error("CIA: no se pudo descifrar %s (código %s)\n%s", info.path.name,
                           p.returncode, detail)
            raise RuntimeError("El desencriptador no ha generado nada. " + (
                detail or "Comprueba que el .cia es un juego tuyo y no está dañado."))
        return out[0], work
    except Exception:
        cleanup(work)
        raise


def cleanup(work: Path | None):
    if work and work.is_relative_to(DATA_DIR / "tmp"):
        shutil.rmtree(work, ignore_errors=True)


def install(cia: Path, azahar_exe: Path, timeout: int = 3600) -> tuple[bool, str]:
    """Instala un .cia descifrado con «azahar -i» (sin abrir el juego)."""
    logs.log.info("CIA: instalando %s en Azahar", cia.name)
    try:
        p = subprocess.run([str(azahar_exe), "-i", str(cia)], cwd=azahar_exe.parent,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, creationflags=_flags())
    except (OSError, subprocess.TimeoutExpired) as e:
        logs.log.error("CIA: fallo al ejecutar Azahar: %s", e)
        return False, f"No se pudo ejecutar Azahar: {e}"
    if p.returncode == 0:
        return True, "Instalado"
    msg = INSTALL_ERRORS.get(p.returncode, f"Azahar ha devuelto el código {p.returncode}.")
    logs.log.error("CIA: Azahar no instaló %s: %s\n%s", cia.name, msg,
                   p.stdout.decode("utf-8", "replace")[-500:])
    return False, msg


def free_space(path: Path) -> int:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return 1 << 62


def space_needed(items: list[CiaInfo]) -> int:
    """Lo que ocupa: la instalación y, si hay que descifrar, una copia temporal."""
    return sum(c.size * (2 if c.encrypted else 1) for c in items)
