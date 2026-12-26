"""Los sonidos del panel: uno por cada cosa que pasa. Son propios (los hace tools/hacer_sonidos.py).

Los reproduce Windows por su cuenta desde el archivo, así que no cuestan nada mientras juegas. Si
está sonando la ruleta, el panel se calla. Fuera de Windows, simplemente no suenan.
"""
from __future__ import annotations

import sys
from pathlib import Path

from .. import ruleta_sonido
from ..logs import log

FOLDER = Path(__file__).resolve().parent.parent / "assets" / "sonidos"
NO_DEFAULT, ASYNC, FROM_FILE = 0x0002, 0x0001, 0x00020000


def path(kind: str) -> Path:
    return FOLDER / f"{kind}.wav"


def play(kind: str):
    if sys.platform != "win32" or ruleta_sonido.busy():
        return
    try:
        import ctypes
        fn = ctypes.WinDLL("winmm").PlaySoundW
        fn.argtypes = (ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint)
        fn.restype = ctypes.c_int
        if not fn(str(path(kind)), None, ASYNC | NO_DEFAULT | FROM_FILE):
            log.info("Panel: Windows no ha podido reproducir «%s»", kind)
    except (OSError, AttributeError):
        log.exception("Panel: sin sonido")
