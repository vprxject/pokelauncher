"""Hace los sonidos del panel de locke: python tools/hacer_sonidos.py [CARPETA]

Todo es síntesis: ni grabaciones ni melodías de ningún juego. Van a la vez que las animaciones de
pokedex/ui/panel_moments.py; si cambian los tiempos allí, cambian aquí. Necesita numpy, que el
launcher no usa: por eso los .wav van ya hechos en pokedex/assets/sonidos.
"""
from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np

RATE = 32000
LEVEL = .26                 # máximo de cada sonido: se oyen por debajo del juego
rng = np.random.default_rng(5)


def T(seconds):
    return np.arange(int(seconds * RATE)) / RATE


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


def low(x, cut):
    """Quita agudos: media móvil dos veces."""
    n = max(1, int(RATE / cut / 2))
    k = np.ones(n) / n
    return np.convolve(np.convolve(x, k, "same"), k, "same")


def bell(note, seconds=.5, bright=1.0):
    """Campanita suave: la nota y unos armónicos que se apagan antes."""
    t = T(seconds)
    s = sum(a * np.sin(2 * np.pi * hz(note) * m * t) * np.exp(-t * (4.5 + 3 * m) * .5 / seconds)
            for m, a in ((1, 1), (2, .32 * bright), (3.01, .14 * bright), (5.4, .05 * bright)))
    return s * np.minimum(1, t / .004) * np.minimum(1, (seconds - t) / .03)


def pluck(note, seconds=.2):
    t = T(seconds)
    return (np.sin(2 * np.pi * hz(note) * t) + .3 * np.sign(np.sin(2 * np.pi * hz(note) * t)) * np.exp(-t * 40)) \
        * np.exp(-t * 18) * np.minimum(1, t / .002)


def slide(a, b, seconds, fall=0.0):
    t = T(seconds)
    f = a * (b / a) ** (t / seconds)
    return np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-t * fall) * np.minimum(1, t / .005) \
        * np.minimum(1, (seconds - t) / .02)


def air(seconds, a, b):
    """Soplido que va de grave a agudo o al revés."""
    x, n = rng.standard_normal(int(seconds * RATE)), 6
    parts = [low(x, a * (b / a) ** (i / (n - 1))) for i in range(n)]
    at = np.linspace(0, n - 1, len(x))
    y = sum(p / np.abs(p).max() * np.clip(1 - np.abs(at - i), 0, 1) for i, p in enumerate(parts))
    return y * np.sin(np.pi * np.linspace(0, 1, len(x))) ** 1.5


def thud(f=70, seconds=.22, hard=.3):
    t = T(seconds)
    return np.sin(2 * np.pi * (f * t + f * .05 * (1 - np.exp(-t * 40)))) * np.exp(-t * 20) \
        + hard * low(rng.standard_normal(len(t)), 1800) * np.exp(-t * 70)


def shimmer(seconds, notes, step=.045, gain=.4):
    out = np.zeros(int((seconds + .5) * RATE))
    for i in range(int(seconds / step)):
        put(out, bell(notes[int(rng.integers(len(notes)))], .35), i * step, gain * (1 - i * step / seconds))
    return out


def put(out, sound, at, gain=1.0):
    i = int(at * RATE)
    n = min(len(sound), len(out) - i)
    out[i:i + n] += sound[:n] * gain


def track(seconds, *parts):
    out = np.zeros(int(seconds * RATE))
    for part in parts:
        put(out, *part)
    return out


def sounds():
    bounce = [(thud(110, .16, .5), .81, .6), (thud(130, .12, .4), 1.11, .35), (thud(140, .1, .4), 1.33, .2)]
    return {
        # la barra se llena y, al saltar el número, tres notas hacia arriba con brillo
        "nivel": track(1.6, (slide(330, 660, .5) * .35, .04), (bell(76, .45), .54, .8), (bell(80, .45), .63, .8),
                       (bell(83, .8), .72, 1), (shimmer(.5, (95, 100, 104)), .78, .35)),
        "evoluciona": track(3.2, (air(1.9, 300, 4200), .1, .35),
                            *[(pluck(64 + (0, 4, 7, 11, 12)[i % 5] + 12 * (i // 7), .16), .25 + 1.65 * (i / 15) ** .8,
                               .25 + .03 * i) for i in range(16)],
                            *[(bell(n, 1.15), 1.98, .55) for n in (64, 71, 76, 80, 83)],
                            (shimmer(.9, (88, 92, 95, 100)), 2.05, .4)),
        # vuelo, tres botes, el meneo y se abre
        "captura": track(3.5, (air(.75, 500, 3000), .02, .4), *bounce,
                         (pluck(79, .09), 1.46, .5), (pluck(76, .09), 1.62, .5), (air(.3, 900, 6000), 1.74, .35),
                         *[(bell(n, .5), 1.80 + i * .11, .55 + .06 * i) for i, n in enumerate((72, 76, 79, 81, 84))],
                         (bell(88, 1.0), 2.42, .6), (shimmer(.7, (91, 96, 100)), 2.45, .3)),
        "saca": track(1.6, (pluck(67, .1), .0, .5), (air(.6, 500, 3000), .1, .35), (air(.25, 900, 6000), .80, .3),
                      (bell(76, .4), .84, .7), (bell(83, .6), .94, .7)),
        "revive": track(1.5, *[(bell(n, .6), .05 + i * .09, .6) for i, n in enumerate((67, 72, 76, 79, 84))],
                        (air(.7, 400, 3500), .0, .25)),
        # vuelo y pitidos de ordenador al guardarse
        "pc": track(2.2, (air(.6, 500, 2600), .05, .4), (thud(120, .14, .4), .75, .5), (air(.5, 900, 3000), .85, .25),
                    (thud(100, .14, .4), 1.50, .5), (pluck(84, .12), 1.58, .6), (pluck(91, .12), 1.68, .6),
                    (pluck(96, .3), 1.78, .6)),
        "medalla": track(2.0, (air(.75, 3500, 700), .05, .35), (thud(85, .25, .6), .83, .9),
                         *[(bell(n, .9), .85, .4) for n in (72, 76, 79)], (bell(84, 1.0), 1.0, .7),
                         (shimmer(.6, (91, 96, 100, 103)), 1.0, .35)),
        "duda": track(.8, (slide(392, 311, .22, 4), .0, .6), (slide(311, 233, .4, 5), .2, .7)),
        "cae": track(1.6, (air(.55, 4500, 600), .12, .5), (thud(62, .3, .6), .66, .9),
                     (bell(63, .6, .4), .74, .5), (bell(58, .8, .4), .95, .6)),
        "vida": track(1.2, (air(.35, 2500, 500), .30, .45), (slide(523, 262, .45, 4), .36, .5),
                      (thud(75, .25), .55, .5)),
        "gana": track(1.2, (air(.35, 600, 4500), .15, .4), (bell(79, .4), .42, .7), (bell(84, .7), .52, .8)),
        "derrota": track(2.6, (air(.35, 600, 2500), .0, .4), (thud(48, .5, .7), .34, 1),
                         *[(bell(n, .9, .3), .55 + i * .26, .5) for i, n in enumerate((60, 58, 56))],
                         (bell(53, 1.2, .3), 1.36, .7), (bell(48, 1.2, .3), 1.36, .5)),
        "liga": track(3.6, (thud(80, .3, .5), .4, .6),
                      *[(bell(n, .5), .42 + i * .12, .6) for i, n in enumerate((67, 72, 76, 79, 76, 79))],
                      *[(bell(n, 1.9), 1.2, .5) for n in (72, 76, 79, 84, 88)],
                      (shimmer(1.8, (91, 96, 100, 103, 108)), 1.25, .3)),
    }


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        Path(__file__).resolve().parent.parent / "pokedex" / "assets" / "sonidos"
    folder.mkdir(parents=True, exist_ok=True)
    for name, x in sounds().items():
        x = low(x, 12000)
        x *= LEVEL / np.abs(x).max()
        x[-400:] *= np.linspace(1, 0, 400)
        with wave.open(str(folder / f"{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes((x * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    main()
