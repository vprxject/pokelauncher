"""Acceso directo con el logo: se ofrece una sola vez y nunca se crea sin preguntar."""
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pokedex import shortcut  # noqa: E402
from pokedex.config import APP_DIR, Config  # noqa: E402
from pokedex.ui import dialogs  # noqa: E402
from pokedex.ui.main_window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


@pytest.fixture
def window(tmp_path, monkeypatch):
    cfg = Config(tmp_path / "config.json")
    cfg["roms_dir"] = str(tmp_path)
    cfg["guia_vista"] = True
    desktop = tmp_path / "Escritorio"
    desktop.mkdir()
    made, asked, said = [], [], []
    monkeypatch.setattr(shortcut, "available", lambda: True)
    monkeypatch.setattr(shortcut, "create", made.append)
    monkeypatch.setattr(dialogs, "_desktop", lambda: desktop)
    for name in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, _n=name: said.append((_n, a[2])))
    w = MainWindow(cfg)
    w.show()
    w.made, w.asked, w.said, w.desktop = made, asked, said, desktop

    def answer(value):
        monkeypatch.setattr(QMessageBox, "question", lambda *a: (asked.append(a[2]), value)[1])
    w.answer = answer
    return w


def test_yes_creates_it_once(window):
    window.answer(QMessageBox.Yes)
    window.offer_shortcut()
    window.offer_shortcut()
    assert window.made == [window.desktop] and len(window.asked) == 1
    assert Config(window.config.path)["acceso_directo"] == str(APP_DIR)
    window.config["acceso_directo"] = "/otra/carpeta"          # ha movido el launcher: ya no abre
    window.offer_shortcut()
    assert len(window.asked) == 2


def test_no_is_final(window):
    window.answer(QMessageBox.No)
    window.offer_shortcut()
    window.config["roms_dir"] = "x"
    window.offer_shortcut()
    assert not window.made and len(window.asked) == 1 and not window.said


def test_warns_before_replacing_and_explains_failure(window, monkeypatch):
    (window.desktop / shortcut.NAME).write_text("otro")
    window.answer(QMessageBox.Yes)

    def fail(_folder):
        raise OSError("0x80070005")
    monkeypatch.setattr(shortcut, "create", fail)
    window.offer_shortcut()
    assert "Ya tienes uno" in window.asked[0]
    assert window.said[0][0] == "warning" and "Abrir PokeLauncher" in window.said[0][1]


def test_portable_has_a_single_file_to_open():
    import re
    text = (Path(APP_DIR) / "tools" / "build_portable.py").read_text(encoding="utf-8")
    items = re.search(r"REPO_ITEMS = \[(.*?)\]", text, re.S).group(1)
    bats = [i for i in re.findall(r'"([^"]+)"', items) if i.endswith((".bat", ".exe"))]
    assert bats == ["Abrir PokeLauncher.bat"]
    assert (Path(APP_DIR) / bats[0]).read_bytes().isascii() and shortcut.ICON.exists()
