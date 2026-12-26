from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices


def open_in_explorer(path: Path, select: bool = False):
    """Abre una carpeta (o señala un archivo) en el Explorador de Windows."""
    path = Path(path)
    if sys.platform == "win32" and select and path.exists():
        subprocess.Popen(["explorer", "/select,", str(path)])
        return
    folder = path if path.is_dir() else path.parent
    folder.mkdir(parents=True, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
