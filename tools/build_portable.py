"""Genera la versión portable de PokeLauncher (Windows x64).

Junta el código del repositorio con:
  - el paquete embebible de Python (python-3.12.x-embed-amd64.zip, de python.org)
  - las wheels de PySide6-Essentials y shiboken6 para win_amd64
  - los emuladores y el randomizer, sin configurar

Uso (funciona en Windows o Linux):

    python tools/build_portable.py ^
        --python-embed python-3.12.10-embed-amd64.zip ^
        --wheels carpeta_con_wheels ^
        --emuladores carpeta_con_mGBA_melonDS_Azahar_UPR-FVX ^
        --version 1.0.0

La carpeta de --emuladores debe contener mGBA/, melonDS/, Azahar/ y UPR-FVX/, y además
PKHeX/ (PKHeX.exe), PokeBridge/ (compilado de tools/pokebridge) y dotnet/ (los zip
«dotnet-runtime» y «windowsdesktop-runtime» de .NET 10 x64 descomprimidos juntos).
Opcional: --licencias con los textos GPL-2.0 y GPL-3.0 para emuladores/LICENCIAS/.
Opcional: --vcruntime con las DLL del runtime de Visual C++ 2015-2022 x64 (msvcp140*.dll,
vcruntime140*.dll; p. ej. del paquete msvc-runtime de PyPI). Se copian junto a azahar.exe
para que Azahar funcione en PCs sin el Visual C++ Redistributable instalado.
Resultado: dist/PokeLauncher-v<versión>-portable-win64.zip
"""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from pokedex import __version__  # noqa: E402

# Lo que va del repositorio a la portable
REPO_ITEMS = [
    "main.py", "pokedex", "iniciar.bat", "instalar.bat", "requirements.txt",
    "README.md", "CHANGELOG.md", "THIRD_PARTY.md", "LICENSE", "LICENSES", "GUIA_COMBATE_ONLINE.txt",
    "ROMs/LEEME.txt", "docs", "tools/pokebridge", "tools/pokepuente",
]
EMULATORS = ["mGBA", "melonDS", "Azahar", "Ryujinx", "UPR-FVX", "PKHeX", "PokeBridge", "dotnet"]
# Idiomas que se dejan de los recursos de .NET (el resto se quita para ahorrar sitio)
DOTNET_LANGS = {"es", "en"}
# Lo que importa Azahar del runtime de Visual C++
VCRUNTIME = ["msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
             "vcruntime140.dll", "vcruntime140_1.dll"]
# Nada de datos de usuario: si el emulador se llegó a abrir, esto no se copia
EXCLUDE_NAMES = {"__pycache__", "config.ini", "melonDS.toml", "qt-config.ini",
                 "settings.txt", "nds.ini"}
EXCLUDE_DIRS_IN_AZAHAR_USER = {"config", "sdmc", "nand", "log", "cache", "shaders",
                               "states", "sysdata", "load", "dump"}


# Ryujinx en modo portable: de su carpeta «portable» solo se lleva el LEEME (nada de claves,
# firmware, partidas ni configuración)
def ignore(src, names):
    skip = {n for n in names if n in EXCLUDE_NAMES or n.endswith((".pyc", ".log"))}
    if Path(src).parent.name == "Ryujinx" and Path(src).name == "portable":
        skip |= {n for n in names if n != "LEEME.txt"}
    if Path(src).name == "Ryujinx":
        skip |= {"Logs"} & set(names)
    if Path(src).name == "user" and Path(src).parent.name == "Azahar":
        skip |= {n for n in names if n in EXCLUDE_DIRS_IN_AZAHAR_USER}
    return skip


def copy_item(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, ignore=ignore, symlinks=False)
    else:
        shutil.copy2(src, dst)


def trim_pyside(pyside: Path):
    """Quita de PySide6 lo que el launcher no usa (QML/Quick, Designer, herramientas
    de desarrollo, cabeceras). El launcher solo usa QtCore, QtGui, QtWidgets y QtNetwork."""
    for d in ["doc", "glue", "include", "lib", "metatypes", "qml", "scripts", "typesystems",
              "plugins/designer", "plugins/qmltooling", "plugins/vectorimageformats"]:
        shutil.rmtree(pyside / d, ignore_errors=True)
    patterns = ["*.exe", "Qt6Quick*.dll", "Qt6Qml*.dll", "Qt6Designer*.dll", "Qt6Labs*.dll",
                "Qt6Lottie*.dll", "QtQuick*.pyd", "QtQml*.pyd", "QtDesigner.pyd", "QtLabs*.pyd",
                "pyside6qml*.dll",
                # plugins cuyas librerías no vienen en PySide6-Essentials
                "plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
                "plugins/imageformats/qpdf.dll"]
    for pat in patterns:
        for f in pyside.glob(pat):
            f.unlink()
    for qm in (pyside / "translations").glob("*.qm"):
        if not qm.stem.endswith(("_es", "_en")):
            qm.unlink()


def install_python(embed_zip: Path, wheels: Path, out: Path):
    py = out / "python"
    with zipfile.ZipFile(embed_zip) as z:
        z.extractall(py)
    site = py / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    found = sorted(wheels.glob("*.whl"))
    names = " ".join(w.name.lower() for w in found)
    if "pyside6_essentials" not in names or "shiboken6" not in names:
        raise SystemExit("Faltan las wheels de PySide6-Essentials y/o shiboken6 (win_amd64)")
    for whl in found:
        with zipfile.ZipFile(whl) as z:
            z.extractall(site)
    trim_pyside(site / "PySide6")
    # python3XX._pth: añade site-packages y la carpeta del launcher (..)
    pth = next(py.glob("python3*._pth"))
    zipname = next(py.glob("python3*.zip")).name
    pth.write_text("\r\n".join([zipname, ".", r"Lib\site-packages", "..", "import site", ""]),
                   encoding="ascii", newline="")


# Nunca en la portable: claves de consola ni el desencriptador de .cia (los pone cada uno)
FORBIDDEN = {"decrypt.exe", "seeddb.bin", "aes_keys.txt", "prod.keys", "title.keys",
             "boot9.bin", "keys.txt"}


def zip_dir(folder: Path, dest: Path):
    bad = [f for f in folder.rglob("*") if f.name.lower() in FORBIDDEN]
    if bad:
        raise SystemExit("No se puede publicar con claves o el desencriptador dentro:\n"
                         + "\n".join(str(f) for f in bad))
    if dest.exists():
        dest.unlink()
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(folder.rglob("*")):
            arc = Path(folder.name) / f.relative_to(folder)
            if f.is_dir():
                if not any(f.iterdir()):
                    z.write(f, arc.as_posix() + "/")
            else:
                z.write(f, arc.as_posix())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--python-embed", type=Path, required=True)
    ap.add_argument("--wheels", type=Path, required=True)
    ap.add_argument("--emuladores", type=Path, required=True)
    ap.add_argument("--licencias", type=Path, help="carpeta con GPL-2.0.txt y GPL-3.0.txt")
    ap.add_argument("--vcruntime", type=Path, help="carpeta con msvcp140*.dll y vcruntime140*.dll")
    ap.add_argument("--version", default=__version__)
    ap.add_argument("--dist", type=Path, default=REPO / "dist")
    args = ap.parse_args()

    out = args.dist / "PokeLauncher"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    for item in REPO_ITEMS:
        copy_item(REPO / item, out / item)
    (out / "data").mkdir()

    emus = out / "emuladores"
    copy_item(REPO / "emuladores" / "LEEME.txt", emus / "LEEME.txt")
    for name in EMULATORS:
        src = args.emuladores / name
        if not src.is_dir():
            raise SystemExit(f"No encuentro {src}")
        copy_item(src, emus / name)
    # .NET: solo español / inglés en los recursos traducidos
    satellites = {"cs", "de", "es", "fr", "it", "ja", "ko", "pl", "pt-BR", "ru", "tr",
                  "zh-Hans", "zh-Hant"}
    for shared in (emus / "dotnet" / "shared").glob("*/*"):
        for sub in shared.iterdir():
            if sub.is_dir() and sub.name in satellites - DOTNET_LANGS:
                shutil.rmtree(sub)
    # modo portable de cada emulador
    (emus / "mGBA" / "portable.ini").touch()
    (emus / "Azahar" / "user").mkdir(exist_ok=True)
    if args.vcruntime:
        for name in VCRUNTIME:
            shutil.copy2(args.vcruntime / name, emus / "Azahar" / name)
    if args.licencias:
        copy_item(args.licencias, emus / "LICENCIAS")

    install_python(args.python_embed, args.wheels, out)

    # Huella de lo que no es código (Python + emuladores): si no cambia entre versiones,
    # basta con el zip pequeño de actualización
    runtime = runtime_id(out)
    meta = {"version": args.version, "runtime": runtime}
    (out / "runtime.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    dest = args.dist / f"PokeLauncher-v{args.version}-portable-win64.zip"
    zip_dir(out, dest)
    print(f"OK -> {dest} ({dest.stat().st_size / 2**20:.0f} MB)")

    # Zip de actualización: solo el código
    upd = args.dist / "actualizacion" / "PokeLauncher"
    shutil.rmtree(upd.parent, ignore_errors=True)
    upd.mkdir(parents=True)
    for item in REPO_ITEMS:
        copy_item(REPO / item, upd / item)
    (upd / "update.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    small = args.dist / f"PokeLauncher-v{args.version}-actualizacion-r{runtime}.zip"
    zip_dir(upd, small)
    shutil.rmtree(upd.parent, ignore_errors=True)
    print(f"OK -> {small} ({small.stat().st_size / 2**20:.1f} MB) · huella {runtime}")


def runtime_id(out: Path) -> str:
    """Huella de python/ y emuladores/ (rutas y tamaños de los archivos)."""
    h = hashlib.sha1()
    for top in ("python", "emuladores"):
        for f in sorted((out / top).rglob("*")):
            if f.is_file() and f.suffix != ".txt":
                h.update(f"{f.relative_to(out).as_posix()}:{f.stat().st_size}\n".encode())
    return h.hexdigest()[:10]


if __name__ == "__main__":
    main()
