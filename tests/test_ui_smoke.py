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
