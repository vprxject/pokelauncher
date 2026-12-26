"""Prueba del acople: abre un emulador, le pega un panel liso y comprueba que lo sigue.

    python prueba_panel.py mgba|azahar|ryujinx|melonds [--auto] [--juego ARCHIVO]

Con --auto hace solo todas las comprobaciones, cierra el emulador y escribe el resultado.
Sin él, se queda abierto para probar a mano. No abre ni toca ninguna partida.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# En el zip el código va en codigo/ para no tocar el launcher que haya en esa carpeta
CODE = next(p for p in (HERE / "codigo", *HERE.parents) if (p / "pokedex").is_dir())
APP = next((p for p in HERE.parents if (p / "emuladores").is_dir()), CODE)
sys.path.insert(0, str(CODE))

from PySide6.QtCore import QProcess, Qt, QTimer                     # noqa: E402
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton,  # noqa: E402
                               QVBoxLayout, QWidget)

from pokedex import procs                                           # noqa: E402
from pokedex.panel import winapi                                    # noqa: E402
from pokedex.panel.dock import Dock, PanelWindow              # noqa: E402
from pokedex.panel.sizes import Rect                                # noqa: E402
from pokedex.ui import theme                                        # noqa: E402

EMUS = {"mgba": ("mGBA/mGBA.exe", "gba", "prueba.gba"),
        "azahar": ("Azahar/azahar.exe", "3ds", "prueba.3dsx"),
        "ryujinx": ("Ryujinx/Ryujinx.exe", "switch", ""),
        "melonds": ("melonDS/melonDS.exe", "nds", "")}
# Pantalla completa con las teclas de fábrica: Alt+Intro en mGBA y F11 en los demás
FULLSCREEN = {"mgba": (0x12, 0x0D), "azahar": (0x7A,), "ryujinx": (0x7A,)}


class Plain(QWidget):
    def __init__(self, test):
        super().__init__()
        self.setObjectName("Prueba")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(f"#Prueba {{ background: {theme.BG}; }}")
        lay = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        lay.addStretch()
        self.clicks = QLabel("Clics: 0")
        lay.addWidget(self.clicks)
        self.count = 0
        row = QHBoxLayout()
        for text, fn in (("Sumar", self.add), ("Cambiar de lado", test.flip),
                         ("Plegar", test.fold)):
            b = QPushButton(text)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.field = QLineEdit(placeholderText="Clic aquí, escribe y pulsa Intro")
        self.field.setFocusPolicy(Qt.ClickFocus)
        self.field.installEventFilter(self)
        self.field.returnPressed.connect(lambda: test.dock.typing(False))
        self.test = test
        lay.addWidget(self.field)

    def eventFilter(self, obj, e):
        if e.type() == e.Type.MouseButtonPress:
            self.test.dock.typing(True)
        return False

    def add(self):
        self.count += 1
        self.clicks.setText(f"Clics: {self.count}")


class Test:
    def __init__(self, app, name: str, auto: bool, game: str):
        self.app, self.name = app, name
        exe, self.platform, own = EMUS[name]
        exe = APP / "emuladores" / exe
        game = game or (str(HERE / own) if own and (HERE / own).exists() else "")
        self.lines: list[str] = []
        self.auto = auto
        if not exe.exists():
            self.say(f"No encuentro {exe.name}. Pon la carpeta prueba-panel dentro de la de PokeLauncher.")
            self.finish(2)
            return
        self.plain = Plain(self)
        self.panel = PanelWindow(self.plain)
        self.proc = QProcess()
        self.proc.setProgram(str(exe))
        self.proc.setArguments([game] if game else [])
        self.proc.setWorkingDirectory(str(exe.parent))
        self.proc.finished.connect(self.closed)
        self.proc.start()
        self.proc.waitForStarted(10000)
        procs.adopt(self.proc.processId())
        self.dock = Dock(self.panel, self.proc.processId(), self.platform)
        self.dock.attached.connect(self.attached)
        self.dock.start()
        self.t0 = time.monotonic()
        self.is_closed = False
        self.started = False
        self.clock = QTimer(interval=200)
        self.clock.timeout.connect(self.refresh)
        self.clock.start()
        if auto:
            QTimer.singleShot(55000, self.too_late)

    # --- ayudas
    def say(self, text: str):
        print(text, flush=True)
        self.lines.append(text)

    def check(self, what: str, ok: bool, extra: str = ""):
        self.say(f"{'BIEN ' if ok else 'FALLO'} {what}{'  ·  ' + extra if extra else ''}")

    def gap(self) -> int | None:
        if not self.dock.hwnd or not self.panel.isVisible():
            return None
        w, p = winapi.frame(self.dock.hwnd), winapi.frame(int(self.panel.winId()))
        return p.x - w.right if self.dock.side == "right" else w.x - p.right

    def glued(self) -> bool:
        if self.gap() != 0:
            return False
        w, p = winapi.frame(self.dock.hwnd), winapi.frame(int(self.panel.winId()))
        return (w.y, w.h) == (p.y, p.h)

    def refresh(self):
        d = self.dock
        if not d.hwnd:
            self.plain.info.setText("Buscando la ventana…")
            return
        w, pic = winapi.frame(d.hwnd), winapi.picture(d.hwnd)
        self.plain.info.setText(
            f"{self.name} · {d.state}\nVentana {w.w}×{w.h}\n"
            f"Imagen {f'{pic[1].w}×{pic[1].h}' if pic else 'sin ventana propia'}\n"
            f"Hueco {self.gap()} px\nEscala de Windows {winapi.dpi(d.hwnd) * 100:.0f} %\n"
            f"Teclado: {'el juego' if winapi.foreground() == d.hwnd else 'otra ventana'}")

    def flip(self):
        self.dock.set_side("left" if self.dock.side == "right" else "right")

    def fold(self):
        self.dock.set_strip(not self.dock.strip)

    # --- guion automático
    def attached(self):
        if self.started:
            return
        self.started = True
        self.say(f"== {self.name}: ventana encontrada a los {time.monotonic() - self.t0:.1f} s")
        if self.auto:
            self.script = self.steps()
            QTimer.singleShot(7000, self.advance)      # que termine de cargar

    def advance(self):
        try:
            QTimer.singleShot(int(next(self.script) * 1000), self.advance)
        except StopIteration:
            pass
        except Exception as e:                         # noqa: BLE001 - que quede escrito
            self.check("la prueba ha terminado", False, repr(e))
            self.finish(1)

    def steps(self):
        d, W = self.dock, winapi
        h = d.hwnd
        work, plan = W.work_area(h), d.plan
        w, pic = W.frame(h), W.picture(h)
        self.say(f"      monitor libre {work.w}×{work.h}, escala {W.dpi(h) * 100:.0f} %, "
                 f"panel {plan.panel.w} px, tipo {W.class_name(h)}")
        self.check("panel pegado y con la misma altura", self.glued(), f"hueco {self.gap()} px")
        size = f"pedido {plan.game[0]}×{plan.game[1]} (×{plan.scale:.2f})"
        if pic:
            self.check("tamaño del juego", pic[1][2:] == plan.game, f"{size}, real {pic[1].w}×{pic[1].h}")
        else:
            self.say(f"NOTA  sin juego abierto no se puede medir la imagen  ·  {size}")
        self.check("todo dentro del monitor", w.x >= work.x and w.right + plan.panel.w <= work.right
                   and w.y >= work.y and w.bottom <= work.bottom)
        W.give_focus(h)
        yield .5
        before = W.foreground()
        d.set_side("left")
        yield 1
        self.check("panel a la izquierda", self.glued(), f"hueco {self.gap()} px")
        d.set_side("right")
        yield 1
        self.check("el panel no se queda el teclado", W.foreground() == before and
                   before != int(self.panel.winId()))
        w = W.frame(h)
        worst = 0
        for i in range(12):                            # como si se arrastrara
            W.move(h, Rect(w.x - 8 * i, w.y + (3 * i if w.bottom + 40 < work.bottom else 0),
                           w.w, w.h))
            yield .03
            worst = max(worst, abs(self.gap() or 0))
        yield 1
        self.check("sigue al mover", self.glued(), f"peor hueco en marcha {worst} px")
        W.move(h, Rect(work.x + 40, work.y + 20, w.w - 160, w.h - 120))
        yield .6
        self.check("sigue al cambiar de tamaño", self.glued(), f"hueco {self.gap()} px")
        d.arrange()
        yield .6
        W.show(h, W.SW_MINIMIZE)
        yield 1
        self.check("se esconde al minimizar", not self.panel.isVisible())
        W.show(h, W.SW_RESTORE)
        yield 1
        self.check("vuelve al restaurar", self.glued(), f"hueco {self.gap()} px")
        normal = W.frame(h)
        W.show(h, W.SW_MAXIMIZE)
        yield 1.2
        w = W.frame(h)
        self.check("maximizar deja sitio al panel", self.glued() and
                   abs(w.w + W.frame(int(self.panel.winId())).w - work.w) <= 2,
                   f"ventana {w.w}×{w.h}")
        W.show(h, W.SW_MAXIMIZE)
        yield 1.2
        self.check("maximizar otra vez lo deja como estaba", W.frame(h) == normal)
        d.set_hidden(True)
        yield .4
        gone = not self.panel.isVisible()
        d.set_hidden(False)
        yield .4
        self.check("ocultar y mostrar", gone and self.glued())
        d.set_strip(True)
        yield .8
        self.check("plegado a una tira", self.glued(),
                   f"tira de {W.frame(int(self.panel.winId())).w} px")
        d.set_strip(False)
        yield .8
        if self.name in FULLSCREEN:
            W.give_focus(h)
            yield .4
            W.press(*FULLSCREEN[self.name])
            yield 1.5
            away = d.state == "completa" and not self.panel.isVisible()
            self.check("se esconde en pantalla completa", away, d.state)
            if away:
                W.press(*FULLSCREEN[self.name])
                yield 1.8
                self.check("y vuelve al salir de ella", self.glued(), f"hueco {self.gap()} px")
        self.say("      cerrando el emulador")
        W.ask_to_close(h)
        for _ in range(75):
            yield .2
            if self.is_closed:
                break
        self.check("el emulador se cierra solo", self.is_closed)
        if not self.is_closed:
            self.proc.kill()
            self.proc.waitForFinished(3000)
        yield .5
        self.check("y el panel con él", not self.panel.isVisible())
        self.finish(0)

    def closed(self, *_):
        self.is_closed = True
        self.dock.stop()
        if not self.auto:
            self.finish(0)
        elif not self.started:
            self.check("ventana encontrada", False, "el emulador se ha cerrado antes")
            self.finish(1)

    def too_late(self):
        self.check("la prueba ha terminado a tiempo", False,
                   "" if self.started else "no ha aparecido ninguna ventana del juego")
        self.finish(1)

    def finish(self, code: int):
        out = HERE / "resultado.txt"
        with out.open("a", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n\n")
        proc = getattr(self, "proc", None)
        if proc and proc.state() != QProcess.NotRunning:
            proc.kill()
            proc.waitForFinished(3000)
        QTimer.singleShot(0, lambda: self.app.exit(code))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("emulador", choices=EMUS)
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--juego", default="")
    a = ap.parse_args()
    if not winapi.AVAILABLE:
        sys.exit("Esta prueba solo funciona en Windows.")
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    theme.apply(app)
    test = Test(app, a.emulador, a.auto, a.juego)
    app.test = test
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
