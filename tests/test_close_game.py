"""«Cerrar juego»: cierre normal, avisos, sala online y emulador que no responde."""
import json
import os
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="usa señales de Linux para simular el emulador")

# «Emuladores» de mentira: uno guarda al cerrarse y otro no hace caso
GOOD = """import pathlib, signal, sys, time
rom = pathlib.Path(sys.argv[1])
def bye(*_):
    rom.with_suffix(".sav").write_bytes(b"guardado al cerrar")
    sys.exit(0)
signal.signal(signal.SIGTERM, bye)
rom.with_suffix(".listo").touch()
time.sleep(60)
"""
STUCK = GOOD.replace("    sys.exit(0)\n", "").replace("time.sleep(60)", "while True: time.sleep(1)") \
    .replace("guardado al cerrar", "sin cerrar")


@pytest.fixture(scope="module")
def app():
    from pokedex.ui import theme
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    theme.apply(a)
    return a


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from pokedex.config import Config
    from pokedex.ui import game_actions, main_window
    monkeypatch.setattr(main_window.MainWindow, "check_leftovers", lambda self: None)
    monkeypatch.setattr(game_actions, "CLOSE_WAIT_MS", 300)
    roms = tmp_path / "roms"
    roms.mkdir()
    (tmp_path / "bk").mkdir()
    (roms / "Pokemon Edicion Rojo Fuego.gba").write_bytes(b"\0" * 0x200)
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"roms_dir": str(roms), "backups_dir": str(tmp_path / "bk"),
                               "update_check": False, "guia_vista": True}))
    w = main_window.MainWindow(Config(cfg))
    w.show()
    w.show_game(w.games[0])
    yield w
    for proc in list(w.running.values()):
        proc.kill()
        proc.waitForFinished(3000)
    w._updating = True
    w.close()


def until(app, what, seconds=8):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "no ha llegado a pasar"
        app.processEvents()
        time.sleep(0.01)


def play(app, w, tmp_path, code):
    emu = tmp_path / "emu.py"
    emu.write_text(f"#!{sys.executable}\n{code}")
    emu.chmod(0o755)
    w.config.emulator("gameboy")["path"] = str(emu)
    g = w.games[0]
    w.launch(g)
    until(app, g.rom_path.with_suffix(".listo").exists)
    w.launched_at = 0
    return g


def answers(monkeypatch, *texts):
    """Contesta a cada pregunta con el botón de ese texto. Devuelve lo que se ha preguntado."""
    seen, left = [], list(texts)

    def fake(box):
        seen.append(box.text() + "\n" + box.informativeText())
        buttons = {b.text(): b for b in box.buttons()}
        want = left.pop(0)
        monkeypatch.setattr(box, "clickedButton", lambda: buttons[want], raising=False)
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", fake)
    return seen


def test_close_normally(app, window, tmp_path, monkeypatch):
    g = play(app, window, tmp_path, GOOD)
    assert window.play_btn.text() == "Cerrar juego" and window.play_btn.isEnabled()
    seen = answers(monkeypatch, "Cancelar", "Cerrar juego")
    window.play_btn.click()
    assert g.id in window.running and not window.closing          # cancelar no toca nada
    window.play_btn.click()
    assert window.play_btn.text() == "Cerrando…" and not window.play_btn.isEnabled()
    until(app, lambda: not window.running)
    assert len(seen) == 2 and "se pierde" in seen[1] and "sala" not in seen[1]
    assert g.rom_path.with_suffix(".sav").read_bytes() == b"guardado al cerrar"
    from pokedex import saves
    assert [b.reason for b in saves.list_backups(g, window.config)] == ["despues"]
    assert window.play_btn.text() == "Jugar" and not window.closing


def test_double_click_on_play_does_not_ask(app, window, tmp_path, monkeypatch):
    play(app, window, tmp_path, GOOD)
    window.launched_at = time.monotonic()
    seen = answers(monkeypatch)
    window.play_btn.click()
    assert not seen and window.running


def test_stuck_emulator_is_only_forced_if_confirmed(app, window, tmp_path, monkeypatch):
    g = play(app, window, tmp_path, STUCK)
    seen = answers(monkeypatch, "Cerrar juego", "Dejarlo abierto", "Cerrar juego", "Forzar cierre")
    window.close_game(g)
    until(app, lambda: len(seen) == 2 and not window.closing)
    assert g.id in window.running and window.play_btn.text() == "Cerrar juego"
    assert "copia recién hecha" in seen[1]                        # la copia va antes de forzar
    from pokedex import saves
    assert [b.reason for b in saves.list_backups(g, window.config)] == ["cierre"]
    window.close_game(g)
    until(app, lambda: not window.running)
    assert len(seen) == 4


def test_question_goes_away_if_the_game_closes(app, window, tmp_path):
    from PySide6.QtCore import QTimer
    g = play(app, window, tmp_path, GOOD)
    QTimer.singleShot(200, window.running[g.id].terminate)
    window.close_game(g)                                          # exec real: vuelve sola
    assert not window.running and not window.closing


def test_open_room(app, window, tmp_path, monkeypatch):
    g = play(app, window, tmp_path, GOOD)
    page = window.online_page
    closed = []
    monkeypatch.setattr(page, "room_of", lambda _g: "mia")
    monkeypatch.setattr(page, "stop_room", lambda: closed.append(not window.running))
    seen = answers(monkeypatch, "Cerrar juego y sala")
    window.close_game(g)
    until(app, lambda: not window.running)
    assert "sala online abierta" in seen[0] and closed == [True]  # la sala, después del juego

    g = play(app, window, tmp_path, GOOD)
    answers(monkeypatch, "Cerrar solo el juego")
    window.close_game(g)
    until(app, lambda: not window.running)
    assert closed == [True]


def test_room_of(app, window):
    from types import SimpleNamespace as NS

    from pokedex import online
    page = window.online_page
    ds3, sw = NS(id="a", platform="3ds"), NS(id="b", platform="switch")
    assert page.room_of(ds3) == page.room_of(sw) == ""
    page.room = object()
    assert page.room_of(ds3) == "mia" and page.room_of(sw) == ""
    page.room, page.joined = None, "a"
    assert page.room_of(ds3) == "otra"
    page.joined, page.invite = None, online.SwitchInvite("x", "sword", "Espada", "0", "", "yo")
    page.host_stack.setCurrentIndex(1)
    assert page.room_of(sw) == "otra" and page.room_of(ds3) == ""
