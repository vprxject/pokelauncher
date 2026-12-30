"""Prueba de humo de la interfaz: se abre la ventana, se recorren pestañas, el panel de
detalle, los menús y todas las páginas de Ajustes sin que salte ningún error."""
import json
import os
import struct

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from test_cia import make_cia  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from pokedex.ui import theme
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    theme.apply(a)
    return a


def test_main_window(app, tmp_path, monkeypatch):
    from pokedex.config import Config
    from pokedex.ui import main_window
    from pokedex.ui.dialogs import SettingsDialog
    from pokedex.ui.widgets import GameListModel

    roms = tmp_path / "roms"
    roms.mkdir()
    ncch = bytearray(0x400)
    ncch[0x100:0x104] = b"NCCH"
    struct.pack_into("<Q", ncch, 0x118, 0x0004000000055D00)          # Pokémon X
    (roms / "x.cxi").write_bytes(bytes(ncch))
    (roms / "Pokemon Edicion Rojo Fuego.gba").write_bytes(b"\0" * 0x200)
    make_cia(roms / "zafiro.cia", encrypted=True)
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"roms_dir": str(roms), "backups_dir": str(tmp_path / "bk"),
                               "update_check": False}))
    monkeypatch.setattr(main_window.MainWindow, "check_leftovers", lambda self: None)
    w = main_window.MainWindow(Config(cfg))
    w.show()
    app.processEvents()
    assert len(w.games) == 3
    for i in range(w.model.rowCount()):
        g = w.model.index(i).data(GameListModel.GameRole)
        w.show_game(g)
        menu = QtWidgets.QMenu()
        w._fill_menu(menu, with_play=True)
        assert menu.actions()
    assert any(g.is_cia for g in w.games)
    for tab in range(w.tabbar.count()):
        w.tabbar.setCurrentIndex(tab)
        app.processEvents()
    w.tabbar.setCurrentIndex(0)
    w.search.setText("zafiro")
    assert w.model.rowCount() == 1
    d = SettingsDialog(w.config, w, games=w.games, tool_dirs=[])
    for row in range(d.nav.count()):
        d.nav.setCurrentRow(row)
        app.processEvents()
    d.reject()
    w._updating = True               # cerrar sin preguntar
    w.close()


def test_switch_cover(app, tmp_path, monkeypatch):
    """La portada descargada sustituye a la generada; una respuesta mala no guarda nada."""
    import types

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    from pokedex.catalog import BY_KEY
    from pokedex.ui import covers
    monkeypatch.setattr(covers, "COVERS_DIR", tmp_path)
    monkeypatch.setattr(covers, "_cache", {})
    loader = covers.CoverLoader()
    loader.asked.add("shield")                    # sin red en las pruebas
    monkeypatch.setattr(covers.CoverLoader, "_instance", loader)
    g = types.SimpleNamespace(id="x", entry=BY_KEY["shield"], platform="switch", gen=8,
                              title="Escudo", randomized=False)
    assert loader.path(g) is None and not covers.cover_for(g).isNull()
    img = QImage(1024, 1024, QImage.Format_RGB32)
    img.fill(QColor("#00FF00"))
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPG")
    told = []
    loader.loaded.connect(lambda: told.append(1))
    target = tmp_path / "switch" / "shield.jpg"
    loader.store(target, b"<html>no</html>")
    assert not target.exists() and not told
    loader.store(target, bytes(buf.data()))
    assert loader.path(g) == target and told
    assert covers.cover_for(g).toImage().pixelColor(150, 200).green() > 200


def test_message_box_fits_its_text(app):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QLabel, QMessageBox
    box = QMessageBox(QMessageBox.Information, "Prueba", "Una frase bastante larga. " * 12,
                      QMessageBox.Ok | QMessageBox.Cancel)
    seen = []

    def look():
        lab = box.findChild(QLabel, "qt_msgbox_label")
        seen.append((lab.wordWrap(), lab.height() >= lab.heightForWidth(lab.width()),
                     box.button(QMessageBox.Cancel).text()))
        box.reject()
    QTimer.singleShot(150, look)
    box.exec()
    assert seen == [(True, True, "Cancelar")]


def test_first_guide_and_new_roms(app, tmp_path, monkeypatch):
    """La guía sale una vez a quien empieza; las ROMs nuevas aparecen solas al volver."""
    from pokedex.config import Config
    from pokedex.ui import main_window
    monkeypatch.setattr(main_window.MainWindow, "check_leftovers", lambda self: None)
    monkeypatch.setattr(main_window.MainWindow, "_after_start", lambda self: None)
    roms = tmp_path / "roms"
    roms.mkdir()

    def window(name, **extra):
        f = tmp_path / name
        f.write_text(json.dumps({"roms_dir": str(roms), "backups_dir": str(tmp_path / "bk"),
                                 "update_check": False, **extra}))
        w = main_window.MainWindow(Config(f))
        w.show()
        app.processEvents()
        return w
    w = window("a.json")
    w.first_guide()
    assert w.guide.isVisible() and w.config.data["guia_vista"]
    w.guide.accept()
    del w.guide
    w.first_guide()
    assert not hasattr(w, "guide")
    assert not w.games
    (roms / "Pokemon Esmeralda.gba").write_bytes(b"\0" * 0x200)
    w._reload_if_new()
    assert len(w.games) == 1
    old = window("b.json", games={"x": {"last_played": "2026-12-01T10:00:00"}})
    old.first_guide()
    assert not hasattr(old, "guide") and old.config.data["guia_vista"]
    for x in (w, old):
        x._updating = True
        x.close()


def test_roulette_spins_and_sounds(app, tmp_path, monkeypatch):
    """La rueda acaba en la opción anunciada, con sonido, y el altavoz lo quita y se recuerda."""
    from PySide6.QtTest import QTest
    from pokedex import ruleta, ruleta_sonido
    from pokedex.config import Config
    from pokedex.ui.ruleta_page import RoulettePage
    played = []
    monkeypatch.setattr(ruleta_sonido, "_play", played.append)
    cfg = Config(tmp_path / "c.json")
    page = RoulettePage(cfg)
    page.resize(1200, 800)
    page.show()
    announced = []
    for c in page.cards.values():
        c.started.connect(lambda card_, option: announced.append((card_, option)))
        c.spin(400)
    for _ in range(100):
        QTest.qWait(50)
        if all(c.current for c in page.cards.values()):
            break
    assert len(announced) == 2
    for card_, option in announced:
        assert card_.current is option
        assert card_.options[card_.wheel.slots[card_.wheel.highlight]] is option
    assert played and all(d[:4] == b"RIFF" for d in played)
    page.sound_btn.click()
    assert played[-1] is None and not page.sound_on()
    count = len(played)
    page.cards["ganador"].spin(200)
    QTest.qWait(600)
    assert len(played) == count
    assert ruleta._store(Config(tmp_path / "c.json"))["sonido"] is False
    page.close()


def test_backup_from_another_pc(app, tmp_path, monkeypatch):
    """Copia de 3DS llevada a un PC sin partida y con otro nombre de ROM: «Abrir carpeta» abre la
    del juego, la copia sale al volver a la ventana y se restaura."""
    from pokedex import saves
    from pokedex.config import Config
    from pokedex.romscan import Game, make_id
    from pokedex.ui import dialogs

    def pc(name, rom):
        root = tmp_path / name
        (root / "bk").mkdir(parents=True)       # si no existe, Config usa la carpeta por defecto
        (root / "config.json").write_text(json.dumps({"backups_dir": str(root / "bk"),
                                                      "azahar_user_dir": str(root / "azahar")}))
        rom = root / rom
        return (Game(make_id(rom, "3ds"), "Pokémon Sol", "3ds", rom, title_id="0004000000164800"),
                Config(root / "config.json"))

    sun, cfg = pc("uno", "Sol.cxi")
    data = saves.save_paths(sun, cfg)[0]
    data.mkdir(parents=True)
    (data / "main").write_bytes(b"partida")
    copy = saves.create_backup(sun, cfg)

    sun, cfg = pc("dos", "Pokemon Sun.cxi")
    opened = []
    monkeypatch.setattr(dialogs, "open_in_explorer", opened.append)
    d = dialogs.BackupsDialog(sun, cfg)
    d.show()
    assert d.backups == []
    d.open_folder()
    assert opened == [saves.game_backup_dir(sun, cfg)] and opened[0].is_dir()
    (opened[0] / copy.name).write_bytes(copy.read_bytes())
    monkeypatch.setattr(d, "isActiveWindow", lambda: True)
    activation = dialogs.QEvent(dialogs.QEvent.ActivationChange)
    d.changeEvent(activation)
    assert [b.path.name for b in d.backups] == [copy.name]
    d.list.setCurrentRow(0)
    d.changeEvent(activation)
    assert d.list.currentRow() == 0                    # no se pierde lo elegido
    saves.restore_backup(sun, cfg, d.backups[0].path)
    assert (saves.save_paths(sun, cfg)[0] / "main").read_bytes() == b"partida"
    d.close()


def test_save_settings(app, tmp_path):
    """Guardar en Ajustes escribe la configuración y cierra la ventana."""
    from pokedex.config import Config
    from pokedex.ui.dialogs import SettingsDialog
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"update_token": "viejo"}))
    d = SettingsDialog(Config(cfg), None, games=[], tool_dirs=[])
    d.ds_scale.setCurrentIndex(d.ds_scale.findData(5))
    d.accept()
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert d.result() == d.DialogCode.Accepted
    assert data["graphics"]["ds_scale"] == 5 and "update_token" not in data


def test_randomizer_page_by_game(app, tmp_path):
    """Cada juego enseña lo suyo, y lo elegido vuelve igual al cargar un preset."""
    from test_core import _cartridge

    from pokedex.config import Config
    from pokedex.ui.rando_page import RandomizerPage
    page = RandomizerPage(Config(tmp_path / "config.json"))
    games = [_cartridge(tmp_path, k) for k in ("crystal", "white2", "shield")]
    page.set_games(games)

    def pick(key):
        row = next(i for i in range(page.game_model.rowCount())
                   if page.game_model.index(i).data(page.game_model.GameRole).id == key)
        page.game_list.setCurrentIndex(page.game_model.index(row))

    def seen(opt):
        return not page.rows[opt].isHidden()
    pick("white2")
    assert seen("BattleStyleMode") and seen("FORCE_CHALLENGE_MODE") and not seen("Starter1")
    page.load_values({**page.values(), "StartersMod": "CUSTOM", "Starter1": 25, "Starter2": 495,
                      "LimitGens": [1, 5]})
    assert seen("Starter1")
    v = page.values()
    assert (v["Starter1"], v["Starter2"], v["LimitGens"]) == (25, 495, [1, 5])
    combo = page.widgets["Starter1"]
    combo.setEditText("eevee")
    combo._tidy()
    assert page.values()["Starter1"] == 133
    combo.setEditText("esto no es un Pokémon")
    combo._tidy()
    assert page.values()["Starter1"] == 133
    pick("crystal")
    assert not seen("BattleStyleMode") and not seen("FORCE_CHALLENGE_MODE")
    assert page.values()["Starter2"] == 0                 # Snivy no existe en Cristal
    pick("shield")
    assert seen("BattleStyleMode") and not seen("LimitGens") and not seen("Starter1")
    assert page.categories.item(page.categories.count() - 1).isHidden()
    page.close()


def test_randomizer_retries_without_candidates(app, tmp_path, monkeypatch):
    import sys

    from PySide6.QtCore import QElapsedTimer
    from test_core import _cartridge

    from pokedex import randomizer as rnd
    from pokedex.config import Config
    from pokedex.ui import rando_page
    page = rando_page.RandomizerPage(Config(tmp_path / "config.json"))
    page.set_games([_cartridge(tmp_path, "firered")])
    page.load_values({**rnd.default_values(), "StartersMod": "RANDOM_WITH_TWO_EVOLUTIONS",
                      "StartersTypeMod": "FIRE_WATER_GRASS", "StartersNoDualTypes": True})
    out, runs = tmp_path / "salida.gba", []

    def command(_config, _game, path, _seed, values, _string):
        runs.append(values)
        code = ("import sys;print('ERROR: RandomizationException: No valid starters');print('\\tat com.uprfvx.random.randomizers."
                "StarterRandomizer.x(S.java:1)');sys.exit(1)" if values["StartersNoDualTypes"]
                else f"open({str(path)!r},'w').close()")
        return sys.executable, ["-c", code], str(tmp_path)
    monkeypatch.setattr(rnd, "find_tools", lambda _c: ("java", "jar", ""))
    monkeypatch.setattr(rnd, "output_path", lambda *_a: out)
    monkeypatch.setattr(rnd, "build_command", command)
    monkeypatch.setattr(rando_page, "ask_name", lambda *_a: "")
    page.start()
    clock = QElapsedTimer()
    clock.start()
    while page.busy() and clock.elapsed() < 20000:
        app.processEvents()
    assert [v["StartersNoDualTypes"] for v in runs] == [True, False] and out.exists()
    assert rnd.read_sidecar(out)["values"]["StartersNoDualTypes"] is False
    assert "Sin doble tipo" in page._changes_text(page.pending["changes"])
    assert "terminó con error" not in page.log.toPlainText()
    page.close()


@pytest.mark.parametrize("key", ["BattleStyleScope", "TrainerBuffScope", "StartersMod"])
def test_short_lists_show_every_option(app, tmp_path, key):
    from pokedex.config import Config
    from pokedex.ui.rando_page import RandomizerPage
    page = RandomizerPage(Config(tmp_path / "config.json"))
    page.show()
    combo = page.widgets[key]
    combo.setEnabled(True)
    combo.showPopup()
    app.processEvents()
    view = combo.view()
    last = view.visualRect(view.model().index(combo.count() - 1, 0))
    assert view.visualRect(view.model().index(0, 0)).top() >= 0
    assert last.height() >= 30 and last.bottom() < view.viewport().height()
    combo.hidePopup()
    page.close()


def test_starter_error_is_explained():
    from pokedex.ui.rando_page import explain_error
    text = explain_error("Could not save ROM: com.uprfvx.random.exceptions.RandomizationException: "
                         "No valid starters of type FIREfound!")
    assert "iniciales" in text


def test_switch_save_in_the_card(app, tmp_path, monkeypatch):
    """La ficha encuentra la partida; si hay varias, «Elegir carpeta» se puede pulsar."""
    from pokedex import saves
    from pokedex.config import Config
    from pokedex.romscan import Game
    from pokedex.ui.main_window import MainWindow
    cfg = Config(tmp_path / "config.json")
    cfg["roms_dir"], cfg["random_dir"] = str(tmp_path / "roms"), str(tmp_path / "rnd")
    exe = tmp_path / "Ryujinx.exe"
    exe.write_bytes(b"MZ")
    cfg.emulator("switch")["path"] = str(exe)
    w = MainWindow(cfg)
    g = Game("sw", "Escudo", "switch", tmp_path / "x.xci", gen=8, title_id="01008DB008C2C000")
    rnd = Game("rnd", "Escudo", "switch", tmp_path / "x.pkmod", gen=8, title_id="01008DB008C2C000", randomized=True)
    folder = tmp_path / "1"
    (folder / "0").mkdir(parents=True)
    found = []
    monkeypatch.setattr(saves, "switch_saves", lambda *_: found)
    w.show_game(g)
    assert "Se crea al guardar" in w.d_info.text()
    found.append(folder)
    (folder / "0" / "main").write_bytes(b"x")
    w.show_game(g)
    assert "Encontrada en Ryujinx" in w.d_info.text()
    w.games = [g, rnd]
    w.running["rnd"] = object()
    assert w.save_in_use(g)                              # el random usa la misma
    w.running.clear()
    assert not w.save_in_use(g)
    found.append(tmp_path / "2")
    asked = []
    monkeypatch.setattr(w, "choose_save_dir", lambda: asked.append(1))
    w.show_game(g)
    assert "Hay varias" in w.d_info.text() and "⋯" not in w.d_info.text()
    w.d_info.linkActivated.emit("carpeta")
    assert asked == [1]
    w.close()
