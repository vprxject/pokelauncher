@echo off
REM Abre PokeLauncher.
REM  - Version portable: usa el Python que viene en la carpeta python\
REM  - Desde el codigo: usa el entorno .venv creado por instalar.bat
cd /d "%~dp0"
if exist "python\pythonw.exe" (
    start "" "python\pythonw.exe" main.py
    exit /b 0
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" main.py
    exit /b 0
)
echo No se encuentra Python para abrir el launcher.
echo.
echo  - Descarga la version portable (Releases en GitHub), que ya lo trae todo, o
echo  - ejecuta instalar.bat (necesitas Python 3.11 o superior instalado).
echo.
pause
exit /b 1
