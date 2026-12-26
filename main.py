"""PokeLauncher — tu colección de Pokémon en el PC.

Ejecuta:  python main.py
"""
import sys

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from pokedex import __version__, logs
from pokedex.config import DATA_DIR, Config
from pokedex.ui.main_window import MainWindow
from pokedex.ui import theme
from pokedex.ui.widgets import app_icon


def main():
    if sys.platform == "win32":
        # Que la barra de tareas muestre el icono de PokeLauncher y no el de Python
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PokeLauncher")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("PokeLauncher")
    theme.apply(app)
    app.setWindowIcon(app_icon())

    def show_error(text):
        QMessageBox.warning(None, "Algo ha fallado",
                            f"{text}\n\nQueda apuntado en data/logs. En Ajustes → Diagnóstico "
                            "puedes copiar un informe para pasarlo.")
    logs.setup(show_error)
    logs.log.info("PokeLauncher %s arrancando", __version__)

    # Una sola instancia: dos launchers a la vez se pisarían partidas, salas y emuladores
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(DATA_DIR / "launcher.lock"))
    lock.setStaleLockTime(0)          # si el anterior murió, el candado se recupera solo
    if not lock.tryLock(100):
        QMessageBox.information(None, "PokeLauncher", "El launcher ya está abierto.")
        sys.exit(0)

    window = MainWindow(Config())
    theme.dark_title_bar(window)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
