@echo off
REM Abre PokeLauncher.
REM  - Version portable: usa el Python que viene en la carpeta python\
REM  - Desde el codigo: usa el entorno .venv creado por instalar.bat
title PokeLauncher
cd /d "%~dp0"
if not exist "main.py" goto suelto
if exist "python\pythonw.exe" (
    start "" "python\pythonw.exe" main.py
    exit /b 0
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" main.py
    exit /b 0
)
if exist "update.json" goto actualizacion
if exist "runtime.json" goto incompleto

echo Esto es el codigo fuente, sin Python ni emuladores.
echo.
echo  - Para jugar, descarga el zip que termina en "portable-win64".
echo  - Si programas, ejecuta antes instalar.bat (necesitas Python 3.11 o superior).
goto descargas

:suelto
echo Este archivo tiene que estar dentro de la carpeta de PokeLauncher.
echo.
echo  - Si lo has abierto desde el zip: haz clic derecho en el zip, elige "Extraer todo"
echo    y abre "Abrir PokeLauncher" en la carpeta que se crea.
echo  - Si lo has movido, vuelve a ponerlo en su carpeta.
echo.
pause
exit /b 1

:actualizacion
echo Has descargado el zip de "actualizacion", que solo lo usa el launcher para
echo actualizarse. Por separado no se abre.
echo.
echo Necesitas el zip que termina en "portable-win64".
goto descargas

:incompleto
echo Falta la carpeta "python" o parte de ella. Puede que el zip no se haya extraido
echo entero o que un antivirus haya quitado algo.
echo.
echo Vuelve a extraer el zip en una carpeta nueva. No borres la que tienes: tus partidas
echo pueden estar dentro.

:descargas
echo.
echo Pulsa una tecla para abrir la pagina de descargas, o cierra esta ventana.
pause >nul
start "" "https://github.com/vprxject/pokelauncher/releases/latest"
exit /b 1
