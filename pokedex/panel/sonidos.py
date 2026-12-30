"""Los sonidos del panel: uno por cada cosa que pasa. Son propios (los hace tools/hacer_sonidos.py).

Los reproduce Windows por su cuenta desde el archivo, así que no cuestan nada mientras juegas. Si
está sonando la ruleta, el panel se calla. Fuera de Windows, simplemente no suenan.

Windows no deja elegir el volumen de estos sonidos: si se baja, se le pasa una copia más floja.
"""
from __future__ import annotations

import functools
import io
import sys
import wave
from array import array
from pathlib import Path

from .. import ruleta_sonido
from ..logs import log

FOLDER = Path(__file__).resolve().parent.parent / "assets" / "sonidos"
NO_DEFAULT, ASYNC, MEMORY, FROM_FILE = 0x0002, 0x0001, 0x0004, 0x00020000

_playing: bytes | None = None      # Windows lee de aquí mientras suena: no se puede soltar


def path(kind: str) -> Path:
    return FOLDER / f"{kind}.wav"


def level(value) -> int:
    """El volumen, de 0 a 100. Si lo guardado no vale, el de siempre."""
    return max(0, min(100, int(value))) if isinstance(value, (int, float)) and value == value else 100


@functools.lru_cache(maxsize=16)
def softer(kind: str, volume: int) -> bytes:
    """El WAV con menos volumen. Al cuadrado: así la mitad del recorrido se oye como la mitad."""
    with wave.open(str(path(kind)), "rb") as w:
        params, data = w.getparams(), array("h", w.readframes(w.getnframes()))
    k, out = (volume / 100) ** 2, io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams(params)
        w.writeframes(array("h", (round(x * k) for x in data)).tobytes())
    return out.getvalue()


def play(kind: str, volume: int = 100):
    global _playing
    volume = level(volume)
    if sys.platform != "win32" or not volume or ruleta_sonido.busy():
        return
    try:
        import ctypes
        fn = ctypes.WinDLL("winmm").PlaySoundW
        fn.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint)
        fn.restype = ctypes.c_int
        if volume == 100:
            ok = fn(ctypes.cast(ctypes.c_wchar_p(str(path(kind))), ctypes.c_void_p), None,
                    ASYNC | NO_DEFAULT | FROM_FILE)
        else:
            data = softer(kind, volume)
            fn(None, None, 0)                        # corta lo anterior antes de soltarlo
            _playing = data
            ok = fn(ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p), None, ASYNC | NO_DEFAULT | MEMORY)
        if not ok:
            log.info("Panel: Windows no ha podido reproducir «%s»", kind)
    except (OSError, AttributeError, EOFError, wave.Error):
        log.exception("Panel: sin sonido")
