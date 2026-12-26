"""Registro de errores de PokeLauncher en data/logs/pokelauncher.log.

Se apunta lo importante (arranque, emuladores, randomizer, PKHeX, ruleta) y cualquier error
inesperado con su traza, para poder ver qué ha pasado aunque el aviso ya se haya cerrado.
"""
from __future__ import annotations

import ipaddress
import logging
import logging.handlers
import os
import re
import sys
import threading
import traceback

from .config import DATA_DIR

LOG_DIR = DATA_DIR / "logs"
LOG_FILE = LOG_DIR / "pokelauncher.log"
log = logging.getLogger("pokelauncher")
_ready = False


# Lo que acompaña a un juego abierto: sus fallos se apuntan, pero no sacan un aviso en mitad
# de la partida
QUIET = ("panel_board.py", "panel_sheets.py", "panel_session.py", "dock.py")


def setup(show_error=None):
    """Prepara el registro y captura los errores sin controlar.

    `show_error(texto)` se llama (si se da) para avisar al usuario de un error inesperado.
    """
    global _ready
    if _ready:
        return
    _ready = True
    log.setLevel(logging.INFO)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3,
                                                       encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s",
                                               "%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)
    except OSError:
        log.addHandler(logging.NullHandler())

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error("Error inesperado:\n%s", text)
        if any(f.filename.endswith(QUIET) for f in traceback.extract_tb(tb)):
            return
        if show_error:
            try:
                show_error(f"{exc_type.__name__}: {exc}")
            except Exception:  # noqa: BLE001 - el aviso nunca debe romper nada más
                pass

    sys.excepthook = hook
    threading.excepthook = lambda args: hook(args.exc_type, args.exc_value, args.exc_traceback)


def tail(lines: int = 60) -> list[str]:
    """Últimas líneas del registro."""
    try:
        with open(LOG_FILE, encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()[-lines:]
    except OSError:
        return []


def _hide_public(m: re.Match) -> str:
    try:
        return "x.x.x.x" if ipaddress.IPv4Address(m.group()).is_global else m.group()
    except ValueError:
        return m.group()


def anonymize(text: str) -> str:
    """Quita del texto lo personal: carpeta de usuario, IPs de Radmin (26.x.x.x) y públicas."""
    home = os.path.expanduser("~")
    if home and home not in ("~", "/"):
        text = re.sub(re.escape(home), "%USERPROFILE%", text, flags=re.I)
    text = re.sub(r"\b26\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", "26.x.x.x", text)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", _hide_public, text)
    return text
