"""Cierra las ventanas de cada prueba: si se quedan vivas, estorban a la siguiente y PySide
puede cascar al terminar."""
import sys

import pytest


@pytest.fixture(autouse=True)
def close_windows():
    yield
    widgets = sys.modules.get("PySide6.QtWidgets")
    app = widgets and widgets.QApplication.instance()
    if not app:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    for w in app.topLevelWidgets():
        w.hide()
        w.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
