@echo off
REM Solo para quien usa el codigo fuente: crea .venv e instala PySide6.
REM La version portable no lo necesita.
cd /d "%~dp0"
if exist "python\pythonw.exe" (
    echo Esta es la version portable: no hace falta instalar nada. Abre "Abrir PokeLauncher.bat"
    pause
    exit /b 0
)
py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist ".venv\Scripts\python.exe" (
    echo No se ha podido crear el entorno. Instala Python 3.11+ desde python.org
    echo marcando "Add Python to PATH" y vuelve a intentarlo.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
echo.
echo Listo. Ahora abre "Abrir PokeLauncher.bat"
pause
