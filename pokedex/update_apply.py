"""Aplica una actualización de PokeLauncher con el launcher ya cerrado.

Se ejecuta suelto (solo biblioteca estándar), desde una copia en data/tmp:
    aplicar_actualizacion.py --pid N --src <PokeLauncher nuevo> --dst <carpeta del launcher>
                             --kind code|full --version X --old Y

- Carpetas del programa (pokedex, docs, tools y, en la completa, python): se sustituyen
  enteras. La anterior se aparta primero y, si algo falla, se vuelve a poner.
- emuladores/ (solo en la completa): se copian los archivos nuevos encima sin borrar nada,
  así se quedan las partidas, la configuración y los juegos instalados.
- data/, ROMs/ y herramientas/: no se tocan (de ROMs/ solo se actualiza el LEEME).
Al terminar deja data/tmp/actualizado.json para que el launcher avise, y lo vuelve a abrir.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

MIRROR = {"pokedex", "docs", "tools", "python"}
MERGE = {"emuladores", "ROMs"}
NEVER = {"data", "herramientas", "update.json"}


def log(dst: Path, text: str):
    try:
        folder = dst / "data" / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "actualizacion.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
    except OSError:
        pass


def wait_pid(pid: int, timeout: float = 90) -> bool:
    end = time.time() + timeout
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, pid)        # SYNCHRONIZE
        if not h:
            return True
        try:
            return k32.WaitForSingleObject(h, int(timeout * 1000)) == 0
        finally:
            k32.CloseHandle(h)
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.3)
    return False


def _retry(fn, *a, tries: int = 20):
    """Windows a veces tarda en soltar un archivo recién cerrado (antivirus, indexador…)."""
    for i in range(tries):
        try:
            return fn(*a)
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.5)


def merge(src: Path, dst: Path):
    for f in src.rglob("*"):
        target = dst / f.relative_to(src)
        if f.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            _retry(shutil.copy2, f, target)


def apply(src: Path, dst: Path, kind: str) -> list[str]:
    """Devuelve lo que se ha cambiado. Si algo falla, deja la versión anterior y relanza."""
    aside = dst / "data" / "tmp" / f"anterior-{int(time.time())}"
    aside.mkdir(parents=True, exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    added: list[Path] = []
    changed: list[str] = []
    try:
        for entry in sorted(src.iterdir()):
            name = entry.name
            if name in NEVER:
                continue
            if kind != "full" and name in ("python", "emuladores", "runtime.json"):
                continue
            target = dst / name
            if entry.is_dir() and name in MIRROR:
                if target.exists():
                    _retry(shutil.move, str(target), str(aside / name))
                    moved.append((aside / name, target))
                added.append(target)
                shutil.copytree(entry, target)
            elif entry.is_dir() and name in MERGE:
                merge(entry, target)
            elif entry.is_dir():
                merge(entry, target)
            else:
                if target.exists():
                    shutil.copy2(target, aside / name)
                    moved.append((aside / name, target))
                _retry(shutil.copy2, entry, target)
            changed.append(name)
    except Exception:
        # Vuelta atrás: quitar lo nuevo a medias y poner lo de antes
        for path in added:
            shutil.rmtree(path, ignore_errors=True)
        for old, target in reversed(moved):
            try:
                if target.is_dir():
                    shutil.rmtree(target, ignore_errors=True)
                if old.is_dir():
                    shutil.move(str(old), str(target))
                elif old.exists():
                    shutil.copy2(old, target)
            except OSError:
                pass
        raise
    shutil.rmtree(aside, ignore_errors=True)
    return changed


def relaunch(dst: Path):
    pyw = dst / "python" / "pythonw.exe"
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    if pyw.exists():
        subprocess.Popen([str(pyw), "main.py"], cwd=str(dst), creationflags=flags, close_fds=True)
    elif sys.platform == "win32" and (dst / "Abrir PokeLauncher.bat").exists():
        subprocess.Popen(["cmd.exe", "/c", "Abrir PokeLauncher.bat"], cwd=str(dst), creationflags=flags,
                         close_fds=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--dst", type=Path, required=True)
    ap.add_argument("--kind", choices=("code", "full"), required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--old", default="?")
    ap.add_argument("--no-relaunch", action="store_true")
    a = ap.parse_args(argv)
    dst = a.dst
    result = {"from": a.old, "to": a.version, "kind": a.kind, "ok": False}
    log(dst, f"Actualizando de v{a.old} a v{a.version} ({a.kind})")
    if not wait_pid(a.pid):
        result["error"] = "El launcher no se ha cerrado a tiempo."
    else:
        time.sleep(0.5)
        try:
            changed = apply(a.src, dst, a.kind)
            result["ok"] = True
            log(dst, "Hecho: " + ", ".join(changed))
        except Exception as e:  # noqa: BLE001
            result["error"] = f"{type(e).__name__}: {e}"
            log(dst, "ERROR, se deja la versión anterior:\n" + traceback.format_exc())
    try:
        out = dst / "data" / "tmp" / "actualizado.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    if not a.no_relaunch:
        relaunch(dst)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
