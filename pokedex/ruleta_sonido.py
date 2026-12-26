"""Sonido de la ruleta, estilo tragaperras. Todo se genera aquí: no hay grabaciones de nadie.

Al empezar una tirada ya se sabe cuándo pasará cada casilla bajo el puntero, así que se prepara
la pista entera (traqueteo, notas, redoble y remate) y se lanza una vez: va clavada a la rueda.
Si giran las dos, sus pistas se mezclan, porque Windows solo reproduce un sonido de este tipo
a la vez. Fuera de Windows, o sin tarjeta de sonido, simplemente no suena.
"""
from __future__ import annotations

import io
import math
import random
import sys
import time
import wave
from array import array
from collections.abc import Callable
from functools import lru_cache
from operator import add

from .logs import log

RATE = 22050
LEVEL = 0.48            # máximo de cada pista: dos a la vez no saturan
LATENCY = 0.04          # lo que tarda Windows en empezar a sonar
SCALE = (0, 4, 7, 12, 16, 12, 7, 4)      # el arpegio que da vueltas mientras corre
CLIMB = (0, 2, 4, 5, 7, 9, 11, 12)       # las últimas casillas suben la escala una a una
ROOT = {"ganador": 72, "perdedor": 60}   # do; la del perdedor suena una octava más grave


def _samples(seconds: float) -> range:
    return range(int(seconds * RATE))


def _freq(note: int) -> float:
    return 440 * 2 ** ((note - 69) / 12)


@lru_cache(maxsize=1)
def _tick() -> array:
    rng = random.Random(7)
    return array("f", (math.exp(-i / RATE * 170) * (0.7 * math.sin(i / RATE * 2 * math.pi * 1750)
                                                    + 0.5 * rng.uniform(-1, 1))
                       for i in _samples(0.03)))


@lru_cache(maxsize=64)
def _bell(note: int, seconds: float) -> array:
    w, fall = 2 * math.pi * _freq(note) / RATE, 5 / (seconds * RATE)
    return array("f", (min(1.0, i / 40) * math.exp(-i * fall)
                       * (math.sin(w * i) + 0.35 * math.sin(2 * w * i)
                          + 0.18 * math.exp(-i * fall * 2) * math.sin(4.2 * w * i))
                       for i in _samples(seconds)))


@lru_cache(maxsize=8)
def _sad(note: int, seconds: float) -> array:
    """Nota de «oooh»: apagada, y se cae al final."""
    out, phase, n = array("f"), 0.0, int(seconds * RATE)
    for i in range(n):
        phase += 2 * math.pi * _freq(note) * (1 - 0.06 * (i / n) ** 2) / RATE
        env = min(1.0, i / 300, (n - i) / 1500)
        out.append(env * (math.sin(phase) + 0.4 * math.sin(2 * phase) + 0.25 * math.sin(3 * phase)))
    return out


@lru_cache(maxsize=2)
def _roll(seconds: float) -> array:
    """Redoble que crece hasta que la rueda se para."""
    out, n = array("f"), int(seconds * RATE)
    w = 2 * math.pi * _freq(48) / RATE
    for i in range(n):
        t = i / n
        beat = 0.5 + 0.5 * math.sin(2 * math.pi * 13 * i / RATE)
        out.append(t ** 1.6 * beat * (math.sin(w * i) + 0.5 * math.sin(2 * w * i)
                                      + 0.3 * math.sin(3 * w * i)) * min(1.0, (n - i) / 400))
    return out


@lru_cache(maxsize=2)
def _ending(good: bool) -> array:
    out = array("f", bytes(4 * int(2.1 * RATE)))
    if good:
        for k, note in enumerate((72, 76, 79, 84, 79, 84)):
            _put(out, _bell(note, 0.5), k * 0.09, 0.5)
        for note in (72, 76, 79, 84):
            _put(out, _bell(note, 1.3), 0.6, 0.3)
        rng = random.Random(3)                       # monedas cayendo
        for k in range(16):
            _put(out, _bell(rng.choice((96, 98, 100, 103)), 0.16), 0.65 + k * 0.07, 0.16)
    else:
        for k, (note, length) in enumerate(((60, 0.3), (58, 0.3), (56, 0.3), (53, 0.95))):
            _put(out, _sad(note, length), k * 0.31, 0.42)
    return out


def _put(out: array, sound: array, at: float, gain: float):
    i = int(at * RATE)
    n = min(len(sound), len(out) - i)
    if n > 0:
        out[i:i + n] = array("f", map(add, out[i:i + n], (gain * v for v in sound[:n])))


def render(crossings: list[float], duration: float, slot_deg: float, wheel: str,
           good: bool) -> array:
    """Pista de una tirada: `crossings` son los segundos en que pasa cada casilla."""
    out = array("f", bytes(4 * int((duration + 2.2) * RATE)))
    root = ROOT.get(wheel, 72)
    step = max(1, round(30 / slot_deg))              # rápido: una nota cada 30°, no por casilla
    last = len(crossings) - len(CLIMB)
    for k, at in enumerate(crossings):
        _put(out, _tick(), at, 0.5)
        if k >= last:
            _put(out, _bell(root + CLIMB[k - last], 0.4), at, 0.5)
        elif k % step == 0:
            _put(out, _bell(root + SCALE[k // step % len(SCALE)], 0.22), at, 0.32)
    roll = min(3.2, duration / 2)
    _put(out, _roll(roll), duration - roll, 0.22)
    _put(out, _ending(good), duration, 1.0)
    top = max(map(abs, out), default=0) or 1
    return array("f", (v * LEVEL / top for v in out))


def mix(tracks: list[tuple[array, float]]) -> bytes:
    """WAV con lo que queda de cada pista, dada como (pista, segundos ya sonados)."""
    rest = [t[max(0, int(at * RATE)):] for t, at in tracks]
    out = array("f", bytes(4 * max(map(len, rest), default=0)))
    for r in rest:
        _put(out, r, 0, 1.0)
    pcm = array("h", (int(max(-1.0, min(1.0, v)) * 32767) for v in out))
    if sys.byteorder == "big":
        pcm.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


# --- reproducir ----------------------------------------------------------------------------------
_playing: bytes | None = None      # Windows lee de aquí mientras suena: no se puede soltar
_until = 0.0                       # cuándo acaba


def busy() -> bool:
    """¿Está sonando la ruleta? Windows solo reproduce un sonido de este tipo a la vez."""
    return time.monotonic() < _until


def _play(data: bytes | None):
    """Suena `data` (un WAV) sin esperar, o se calla con None."""
    global _playing, _until
    _until = time.monotonic() + len(data) / 2 / RATE if data else 0.0
    if sys.platform != "win32":
        return
    import ctypes
    fn = ctypes.WinDLL("winmm").PlaySoundW
    fn.argtypes = (ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint)
    fn.restype = ctypes.c_int
    fn(None, None, 0)                                # corta lo anterior antes de soltarlo
    _playing = data
    if data and not fn(data, None, 0x0001 | 0x0002 | 0x0004):   # ASYNC | NODEFAULT | MEMORY
        log.info("Ruleta: Windows no ha podido reproducir el sonido")


class Player:
    """Las tiradas que están sonando. `play()` las mezcla desde donde va cada una."""

    def __init__(self):
        self.tracks: dict[str, tuple[array, float]] = {}     # rueda → pista, cuándo empezó

    def add(self, wheel: str, track: array, elapsed: float):
        self.tracks[wheel] = (track, time.perf_counter() - elapsed)

    def play(self, output: Callable[[bytes | None], None] | None = None):
        now = time.perf_counter() + LATENCY
        self.tracks = {w: (t, t0) for w, (t, t0) in self.tracks.items()
                       if (now - t0) * RATE < len(t)}
        (output or _play)(mix([(t, now - t0) for t, t0 in self.tracks.values()])
                          if self.tracks else None)

    def silence(self):
        """Se calla, pero recuerda por dónde va por si se vuelve a activar a media tirada."""
        _play(None)

    def stop(self):
        self.tracks.clear()
        _play(None)
