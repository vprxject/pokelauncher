"""Diagnóstico: comprueba que todo lo que usa PokeLauncher está en su sitio y funciona.

`run(config, games)` devuelve una lista de `Check` agrupados por categoría y `report()` los
convierte en un texto para copiar y pegar (sin rutas personales ni IPs).
"""
from __future__ import annotations

import platform
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import __version__, logs, pkhex, procs
from . import randomizer as rnd
from .catalog import PLATFORMS
from .config import APP_DIR, Config, expand

OK, INFO, WARN, ERROR = "ok", "info", "warn", "error"
STATUS_TEXT = {OK: "OK", INFO: "INFO", WARN: "AVISO", ERROR: "ERROR"}
MAX_SAVES_READ = 12           # partidas que se leen con PKHeX (cada una tarda un poco)


@dataclass
class Check:
    group: str
    name: str
    status: str
    detail: str = ""
    hint: str = ""


def _flags():
    return subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".pl-test-", delete=True):
            pass
        return True
    except OSError:
        return False


def _short(path) -> str:
    """Ruta relativa a la carpeta del launcher si está dentro (más corta y sin datos personales)."""
    p = Path(path)
    try:
        return str(p.resolve().relative_to(APP_DIR))
    except (ValueError, OSError):
        return logs.anonymize(str(p))


# --- comprobaciones ---------------------------------------------------------------------------
def check_system(config: Config) -> list[Check]:
    g = "Sistema"
    out = [Check(g, "PokeLauncher", INFO, f"v{__version__}"),
           Check(g, "Sistema operativo", INFO, f"{platform.system()} {platform.release()} "
                                               f"({platform.machine()})"),
           Check(g, "Python", INFO, platform.python_version())]
    try:
        import PySide6
        out.append(Check(g, "PySide6", INFO, PySide6.__version__))
    except Exception:  # noqa: BLE001
        out.append(Check(g, "PySide6", ERROR, "No se puede cargar"))
    data = APP_DIR / "data"
    if _writable(data):
        out.append(Check(g, "Carpeta del launcher", OK, "Se puede escribir en data/"))
    else:
        out.append(Check(g, "Carpeta del launcher", ERROR, "No se puede escribir en data/",
                         "Saca el launcher de Archivos de programa o de una carpeta protegida."))
    if not str(APP_DIR).isascii():
        out.append(Check(g, "Ruta de la carpeta", WARN, "Tiene tildes o caracteres especiales",
                         "Algunos emuladores fallan con rutas así; mejor una carpeta sin tildes."))
    return out


def check_roms(config: Config, games) -> list[Check]:
    g = "Juegos"
    out = []
    roms = expand(config.data.get("roms_dir", ""))
    if not config.data.get("roms_dir"):
        out.append(Check(g, "Carpeta de ROMs", ERROR, "Sin configurar", "Elígela en Ajustes › General."))
    elif not roms.is_dir():
        out.append(Check(g, "Carpeta de ROMs", ERROR, f"No existe: {_short(roms)}",
                         "Elígela otra vez en Ajustes › General."))
    else:
        out.append(Check(g, "Carpeta de ROMs", OK, _short(roms)))
    base = [x for x in games if not x.randomized]
    randomized = [x for x in games if x.randomized]
    if base:
        by = Counter(PLATFORMS.get(x.platform, {}).get("short", x.platform) for x in base)
        out.append(Check(g, "Juegos detectados", OK,
                         f"{len(base)} en total (" + ", ".join(f"{n} de {p}" for p, n in by.most_common()) + ")"))
    else:
        out.append(Check(g, "Juegos detectados", WARN, "Ninguno",
                         "Mete tus ROMs en la carpeta de ROMs y pulsa F5."))
    unknown = [x for x in base if not x.gen]
    if unknown:
        out.append(Check(g, "Sin identificar", WARN, ", ".join(x.rom_path.name for x in unknown[:6])
                         + ("…" if len(unknown) > 6 else ""),
                         "Salen en «Otras ROMs». Si es un juego de Pokémon, pásame el nombre."))
    out.append(Check(g, "Randomizadas", INFO, str(len(randomized))))
    backups = config.backups_dir
    out.append(Check(g, "Carpeta de copias", OK if _writable(backups) else ERROR, _short(backups),
                     "" if _writable(backups) else "No se puede escribir: elige otra en Ajustes."))
    rdir = rnd.random_dir(config)
    out.append(Check(g, "Carpeta de randomizadas", OK if _writable(rdir) else ERROR, _short(rdir),
                     "" if _writable(rdir) else "No se puede escribir: elige otra en Ajustes."))
    return out


def check_emulators(config: Config, games) -> list[Check]:
    g = "Emuladores"
    out = []
    used = {x.platform for x in games}
    names = {"gameboy": ("Game Boy / GBA (mGBA)", {"gb", "gbc", "gba"}),
             "nds": ("Nintendo DS (melonDS)", {"nds"}),
             "3ds": ("Nintendo 3DS (Azahar)", {"3ds"}),
             "switch": ("Switch", {"switch"})}
    for key, (title, plats) in names.items():
        path = config.emulator(key).get("path", "")
        needed = bool(used & plats)
        if path and expand(path).exists():
            out.append(Check(g, title, OK, _short(path)))
        elif key == "switch" and not needed:
            out.append(Check(g, title, INFO, "Sin configurar (no tienes juegos de Switch)"))
        else:
            out.append(Check(g, title, ERROR if needed else WARN,
                             f"No encontrado{': ' + _short(path) if path else ''}",
                             "Elige el .exe en Ajustes › Emuladores."))
    user = config.data.get("azahar_user_dir", "")
    if "3ds" in used:
        ok = bool(user) and expand(user).is_dir()
        out.append(Check(g, "Datos de Azahar", OK if ok else WARN,
                         _short(user) if user else "Sin configurar",
                         "" if ok else "Ajustes › Emuladores › carpeta de datos de Azahar."))
    return out


def check_randomizer(config: Config) -> list[Check]:
    g = "Randomizer"
    java, jar, msg = rnd.find_tools(config)
    out = []
    if not jar:
        return [Check(g, "UPR-FVX", ERROR, msg or "No encontrado",
                      "Ajustes › Emuladores › carpeta del randomizer.")]
    out.append(Check(g, "UPR-FVX", OK, _short(jar)))
    if not java:
        out.append(Check(g, "Java", ERROR, msg or "No encontrado"))
        return out
    try:
        proc = subprocess.run([str(java), "-version"], capture_output=True, timeout=20,
                              creationflags=_flags())
        text = (proc.stderr or proc.stdout).decode("utf-8", "replace")
        m = re.search(r'version "([^"]+)"', text)
        bits = "64 bits" if "64-Bit" in text else "32 bits"
        if proc.returncode == 0:
            st = OK if bits == "64 bits" else WARN
            out.append(Check(g, "Java", st, f"{m.group(1) if m else '?'}, {bits}",
                             "" if st == OK else "Con Java de 32 bits no se pueden randomizar "
                                                 "juegos de 3DS."))
        else:
            out.append(Check(g, "Java", ERROR, f"No arranca (código {proc.returncode})"))
    except (OSError, subprocess.TimeoutExpired) as e:
        out.append(Check(g, "Java", ERROR, f"No arranca: {e}"))
    helper = rnd.JAVA_DIR / "PokedexRando.class"
    out.append(Check(g, "Puente del launcher", OK if helper.exists() else ERROR,
                     "PokedexRando.class" if helper.exists() else "Falta pokedex/java/PokedexRando.class"))
    return out


def check_pkhex(config: Config) -> list[Check]:
    g = "PKHeX"
    out = []
    exe = pkhex.dotnet_exe()
    if exe:
        shared = exe.resolve().parent / "shared"
        versions = sorted(p.name for p in (shared / "Microsoft.NETCore.App").glob("*")) \
            if (shared / "Microsoft.NETCore.App").is_dir() else []
        desktop = (shared / "Microsoft.WindowsDesktop.App").is_dir()
        where = "incluido" if exe.parent == pkhex.BUNDLED_DOTNET else "del sistema"
        out.append(Check(g, ".NET", OK, f"{', '.join(versions) or '?'} ({where})"))
        if sys.platform == "win32" and not desktop:
            out.append(Check(g, ".NET Desktop", WARN, "Falta el Windows Desktop Runtime",
                             "PKHeX no abrirá sin él; la ruleta sí funciona."))
    else:
        out.append(Check(g, ".NET", ERROR, "No encontrado",
                         "Falta emuladores/dotnet (versión portable) o instala .NET Desktop Runtime 10."))
    tool = pkhex.pkhex_path(config)
    out.append(Check(g, "PKHeX", OK if tool else WARN, _short(tool) if tool else "No encontrado",
                     "" if tool else "Sin él no se abre el editor; la ruleta sigue funcionando."))
    if not pkhex.BRIDGE_DLL.exists():
        out.append(Check(g, "PokeBridge", ERROR, "Falta emuladores/PokeBridge",
                         "Sin él la ruleta no puede aplicar nada a la partida."))
    elif exe:
        try:
            data = pkhex._run(["version"], timeout=60)
            core = ".".join(str(data.get("core", "?")).split(".")[:3])
            out.append(Check(g, "PokeBridge", OK, f"v{data.get('bridge')} con PKHeX.Core {core}"))
        except pkhex.PKHeXError as e:
            out.append(Check(g, "PokeBridge", ERROR, str(e).splitlines()[0]))
    return out


def check_saves(config: Config, games) -> list[Check]:
    g = "Partidas"
    out = []
    bridge_ok = pkhex.bridge_ready()[0]
    read = 0
    for game in sorted((x for x in games if x.gen), key=lambda x: x.sort_key):
        label = game.title + (" (random)" if game.randomized else "")
        path = pkhex.save_file(game, config)
        if not path:
            out.append(Check(g, label, INFO, "Sin partida guardada todavía"))
            continue
        if not bridge_ok or read >= MAX_SAVES_READ:
            out.append(Check(g, label, OK, path.name))
            continue
        read += 1
        try:
            info = pkhex.load(path)
            party = len(info.get("party", []))
            out.append(Check(g, label, OK, f"{path.name}, de {info.get('trainer')}, "
                                           f"{party} en el equipo"))
        except pkhex.PKHeXError as e:
            out.append(Check(g, label, WARN, f"{path.name}: {str(e).splitlines()[0]}",
                             "La ruleta no podrá aplicar cambios a esta partida."))
    if not out:
        out.append(Check(g, "Partidas", INFO, "No hay juegos identificados"))
    return out


DIRECT_WHY = {
    "no_router": "Tu router no deja abrir puertos (UPnP apagado o no lo tiene).",
    "cgnat": "Tu compañía no te da una IP pública, así que nadie puede entrar directo a tu PC.",
    "double": "Hay otro router por delante del tuyo, así que nadie puede entrar directo a tu PC.",
    "refused": "Tu router no ha querido contestar.",
}


def check_direct(config: Config) -> Check:
    """¿Podrías crear tú una sala de 3DS sin Radmin? Pregunta al router, sin abrir nada."""
    from . import online, upnp
    g, name = "Online", "Conexión directa (3DS)"
    if config.data.get("online_modo") != "router":
        from . import bridge
        if bridge.EXE.exists():
            return Check(g, "Conexión automática (3DS)", OK, "Lista: no necesita tocar el router")
        return Check(g, "Conexión automática (3DS)", WARN, "Falta pokepuente en la carpeta del launcher",
                     "Mira si lo ha apartado el antivirus o descarga PokeLauncher otra vez.")
    try:
        upnp.look([ip for _n, ip in online.local_ips() if not ip.startswith(online.RADMIN_PREFIX)])
    except upnp.UpnpError as e:
        logs.log.info("Diagnóstico: sin conexión directa (%s)", e)
        if config.data.get("online_manual"):
            return Check(g, name, INFO, "Con la regla que abriste a mano en el router")
        return Check(g, name, INFO, DIRECT_WHY.get(e.why, DIRECT_WHY["refused"])
                     + " Al crear una sala de 3DS sale una guía para arreglarlo.")
    return Check(g, name, OK, "Tu router puede abrir la sala")


def check_online(config: Config, games=()) -> list[Check]:
    g = "Online"
    from . import online
    out = []
    try:
        ip = online.radmin_ip()
    except Exception:  # noqa: BLE001 - sin red Qt también vale
        ip = None
    spare = "Solo hace falta en 3DS si no usáis la conexión automática."
    out.append(Check(g, "Radmin VPN", OK if ip else INFO,
                     "Conectado (26.x.x.x)" if ip else "No detectado", "" if ip else spare))
    room = online.room_exe(config)
    out.append(Check(g, "Servidor de salas", OK if room else WARN,
                     "azahar-room" if room else "No encontrado junto a Azahar"))
    from . import netsetup
    direct = None
    if any(x.platform == "3ds" for x in games):
        direct = check_direct(config)
        out.insert(0, direct)
    if sys.platform == "win32":
        installed = netsetup.radmin_installed()
        if not installed:
            at = next(i for i, c in enumerate(out) if c.name == "Radmin VPN")
            out[at] = Check(g, "Radmin VPN", INFO, "No instalado", spare)
        port = int(config.data.get("online_port", online.DEFAULT_PORT))
        ready = netsetup.firewall_ready(port, room, config.data.get("online_modo") == "router")
        out.append(Check(g, "Firewall de la sala", OK if ready else INFO,
                         f"Reglas puestas (puerto {port})" if ready else "Aún sin reglas",
                         "" if ready else "Se ponen solas si creas una sala con Radmin VPN o con tu router."))
    want = netsetup.online_name(config)
    user = config.data.get("azahar_user_dir", "")
    have = netsetup.console_name(user) if user else None
    if have is None:
        out.append(Check(g, "Nombre en la sala", INFO, f"{want} (se pone al abrir Azahar)"))
    else:
        out.append(Check(g, "Nombre en la sala", OK if have == want else INFO,
                         want if have == want else f"Azahar tiene «{have}»; se cambia a «{want}» "
                                                   "al entrar en una sala"))
    return out


def check_cia(config: Config, games) -> list[Check]:
    from . import cia
    g = ".cia de 3DS"
    pending = [x for x in games if getattr(x, "is_cia", False)]
    if not pending:
        return []
    out = [Check(g, "Sin instalar", INFO, f"{len(pending)} juego{'s' * (len(pending) != 1)}",
                 "En la Biblioteca, «Instalar en Azahar».")]
    if any(x.cia.encrypted for x in pending):
        tool = cia.decryptor_dir(config)
        out.append(Check(g, "Desencriptador", OK if tool else WARN,
                         "Listo" if tool else "No está",
                         "" if tool else "Hay .cia cifrados: se pide al instalarlos."))
    return out


def check_switch(config: Config, games) -> list[Check]:
    from . import switch
    if not any(getattr(x, "platform", "") == "switch" for x in games):
        return []
    g = "Switch"
    exe = switch.ryujinx_exe(config)
    if not exe:
        return [Check(g, "Emulador", INFO, "No es el Ryujinx de PokeLauncher",
                      "Las claves y el firmware se ponen en tu emulador.")]
    k, f = switch.keys_ok(exe), switch.firmware_ok(exe)
    out = [Check(g, "Claves", OK if k else ERROR, "Puestas" if k else "Faltan",
                 "" if k else "Ajustes › Emuladores › Preparar Switch."),
           Check(g, "Firmware", OK if f else WARN, "Instalado" if f else "Falta",
                 "" if f else "Ajustes › Emuladores › Preparar Switch.")]
    return out + check_switch_rando(config, exe, games)


def check_switch_rando(config: Config, exe: Path, games) -> list[Check]:
    """Lo que necesita el randomizer de Espada y Escudo: actualización y datos del juego."""
    from . import switch, swsh
    out, seen = [], set()
    for x in games:
        tid = (getattr(x, "title_id", None) or "").upper()
        if tid not in swsh.TITLE_IDS or tid in seen or x.randomized:
            continue
        seen.add(tid)
        name = f"Randomizer de {swsh.TITLE_IDS[tid]}"
        folder = switch.data_dir(tid)
        if not (switch.has_update(exe, tid) or switch.find_update(config.data.get("roms_dir", ""),
                                                                  tid)):
            out.append(Check("Switch", name, INFO, "Falta la actualización 1.3.2 del juego en la "
                                                   "carpeta de ROMs"))
        elif not folder.is_dir() or not any(folder.iterdir()):
            out.append(Check("Switch", name, INFO, "Sin preparar. Se hace una vez, al randomizarlo"))
        else:
            try:
                swsh.check(folder)
                out.append(Check("Switch", name, OK, "Listo"))
            except (swsh.SwshError, OSError) as e:
                out.append(Check("Switch", name, WARN, str(e),
                                 f"Borra la carpeta {_short(folder)} y vuelve a randomizarlo: se "
                                 "preparan otra vez."))
        left = switch.extract_dir(tid)
        if left.is_dir() and any(left.iterdir()):
            out.append(Check("Switch", f"Restos de {swsh.TITLE_IDS[tid]}", WARN,
                             "Quedan los datos que sacó Ryujinx, que ocupan mucho",
                             f"Si no lo estás preparando ahora, borra {_short(left)}."))
    return out


def check_leftovers(config: Config, tool_dirs) -> list[Check]:
    found = procs.find_any(tool_dirs) if tool_dirs else []
    if not found:
        return [Check("Procesos", "Procesos colgados", OK, "Ninguno")]
    names = sorted({Path(p).name for _, p in found})
    return [Check("Procesos", "Procesos colgados", WARN, ", ".join(names),
                  "Si no los estás usando, ciérralos (al abrir el launcher te lo ofrece).")]


def run(config: Config, games, tool_dirs=()) -> list[Check]:
    checks: list[Check] = []
    steps = (lambda: check_system(config), lambda: check_roms(config, games),
             lambda: check_emulators(config, games), lambda: check_randomizer(config),
             lambda: check_pkhex(config), lambda: check_saves(config, games),
             lambda: check_online(config, games), lambda: check_cia(config, games),
             lambda: check_switch(config, games),
             lambda: check_leftovers(config, list(tool_dirs)))
    for step in steps:
        try:
            checks.extend(step())
        except Exception as e:  # noqa: BLE001 - una comprobación rota no tumba las demás
            logs.log.exception("Diagnóstico: fallo en una comprobación")
            checks.append(Check("Diagnóstico", "Comprobación", ERROR, f"Falló: {e}"))
    worst = summary(checks)
    logs.log.info("Diagnóstico: %d errores, %d avisos", worst[ERROR], worst[WARN])
    return checks


def summary(checks) -> Counter:
    return Counter(c.status for c in checks)


def report(checks, log_lines: int = 40) -> str:
    """Informe en texto para copiar y pegar."""
    lines = [f"PokeLauncher v{__version__}, diagnóstico", ""]
    s = summary(checks)
    lines.append(f"{s[ERROR]} errores, {s[WARN]} avisos, {s[OK]} bien")
    group = None
    for c in checks:
        if c.group != group:
            group = c.group
            lines += ["", f"## {group}"]
        line = f"[{STATUS_TEXT[c.status]}] {c.name}"
        if c.detail:
            line += f": {c.detail}"
        lines.append(line)
        if c.hint and c.status in (WARN, ERROR):
            lines.append(f"        → {c.hint}")
    tail = logs.tail(log_lines)
    if tail:
        lines += ["", "## Últimas líneas del registro", *tail]
    return logs.anonymize("\n".join(lines))
