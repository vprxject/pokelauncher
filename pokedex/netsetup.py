"""Automatiza lo pesado del combate online en Windows.

- Firewall: reglas para que la sala acepte conexiones (con el aviso de permisos de Windows, una
  sola vez). De Internet solo entra el puerto UDP de la sala y solo a azahar-room; lo demás,
  solo desde la red de Radmin y la de casa.
- Radmin VPN: detectar si está instalado, abierto y conectado; descargar el instalador oficial,
  comprobar su firma e instalarlo.
- Azahar: dejar puesta la sala (IP, puerto, nombre de la consola) y conectarse solo
  («Multijugador › Conectar a sala» + «Conectar») mandando el atajo de teclado a su ventana.
- Comprobación: el anfitrión abre un puerto TCP pequeño (puerto de la sala + 1) y el invitado
  lo prueba antes de abrir Azahar, para saber si de verdad llega al otro PC.
"""
from __future__ import annotations

import getpass
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request
from pathlib import Path

from . import logs
from .config import Config, expand
from .graphics import set_values

IS_WIN = sys.platform == "win32"
PROBE_OFFSET = 1                       # puerto de comprobación = puerto de la sala + 1
PROBE_HELLO = b"POKELAUNCHER"
RADMIN_GUI = Path(r"C:\Program Files (x86)\Radmin VPN\RvRvpnGui.exe")
RADMIN_URL = "https://download.radmin-vpn.com/download/files/Radmin_VPN_2.0.4899.9.exe"
RADMIN_PAGE = "https://www.radmin-vpn.com/"
RADMIN_SIGNER = "Famatech"
REMOTE_SCOPE = "26.0.0.0/8,LocalSubnet"   # solo la red de Radmin y la red de casa
CONNECT_HOTKEY = "Ctrl+Alt+Shift+J"     # atajo que el launcher le pone a «Conectar a sala»
SHORTCUT_KEY = r"Shortcuts\Main%20Window\Multiplayer%20Direct%20Connect%20to%20Room\KeySeq"
CFG_PATH = Path("nand/data/00000000000000000000000000000000/sysdata/00010017/00000000/config")
USERNAME_BLOCK = 0x000A0000
NAME_RE = re.compile(r"^[A-Za-z0-9._\- ]{4,10}$")


def _flags():
    return subprocess.CREATE_NO_WINDOW if IS_WIN else 0


# --- nombre en el online ----------------------------------------------------------------------
def clean_name(text: str) -> str:
    """Nombre válido para Azahar: 4-10 caracteres, letras sin tilde, números, . _ - y espacio."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^A-Za-z0-9._\- ]", "", t).strip()[:10].strip()
    if len(t) < 4:
        t = (t + "Trainer")[:10] if t else "Entrenador"[:10]
    return t


def default_name() -> str:
    try:
        return clean_name(getpass.getuser())
    except Exception:  # noqa: BLE001
        return "Entrenador"


def online_name(config: Config) -> str:
    name = config.data.get("online_nick") or ""
    return name if NAME_RE.match(name) else default_name()


def set_console_name(user_dir: str | Path, name: str) -> bool:
    """Cambia el nombre de la «consola» de Azahar (el que se ve en la sala).

    Si dos jugadores tienen el mismo (por defecto «AZAHAR») la sala rechaza al segundo.
    Devuelve False si todavía no existe la configuración (Azahar no se ha abierto nunca).
    """
    path = expand(str(user_dir)) / CFG_PATH
    if not path.exists():
        return False
    data = bytearray(path.read_bytes())
    count = struct.unpack_from("<H", data, 0)[0]
    encoded = name[:10].encode("utf-16-le").ljust(20, b"\0")
    for i in range(min(count, 1479)):
        block_id, offset, size, _flags_ = struct.unpack_from("<IIHH", data, 4 + i * 12)
        if block_id == USERNAME_BLOCK and size == 0x1C and offset + size <= len(data):
            if bytes(data[offset:offset + 20]) == encoded:
                return True
            data[offset:offset + 20] = encoded
            data[offset + 20:offset + 28] = b"\0" * 8
            path.write_bytes(bytes(data))
            logs.log.info("Online: nombre de consola de Azahar → %s", name)
            return True
    return False


def console_name(user_dir: str | Path) -> str | None:
    path = expand(str(user_dir)) / CFG_PATH
    if not path.exists():
        return None
    data = path.read_bytes()
    count = struct.unpack_from("<H", data, 0)[0]
    for i in range(min(count, 1479)):
        block_id, offset, size, _f = struct.unpack_from("<IIHH", data, 4 + i * 12)
        if block_id == USERNAME_BLOCK:
            return data[offset:offset + 20].decode("utf-16-le", "replace").rstrip("\0 ")
    return None


# --- Azahar -----------------------------------------------------------------------------------
def needs_first_run(config: Config) -> bool:
    """¿Azahar no se ha abierto nunca? Sin su configuración no se puede poner ni el nombre."""
    user_dir = config.data.get("azahar_user_dir", "")
    exe = config.emulator("3ds").get("path", "")
    return bool(user_dir and exe) and expand(exe).is_file() and \
        not (expand(user_dir) / CFG_PATH).exists()


def first_run(config: Config, timeout: float = 20.0) -> bool:
    """Abre y cierra Azahar una vez (sin juego) para que cree su configuración."""
    exe = expand(config.emulator("3ds")["path"])
    cfg = expand(config.data["azahar_user_dir"]) / CFG_PATH
    try:
        info = None
        if IS_WIN:
            info = subprocess.STARTUPINFO()
            info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            info.wShowWindow = 7                 # minimizada y sin quitar el foco
        p = subprocess.Popen([str(exe)], cwd=str(exe.parent), startupinfo=info)
    except OSError as e:
        logs.log.warning("Online: no se pudo preparar Azahar: %s", e)
        return False
    end = time.time() + timeout
    while time.time() < end and p.poll() is None and not cfg.exists():
        time.sleep(0.2)
    try:
        if p.poll() is None:
            time.sleep(1.5)                      # que acabe de escribir
            if IS_WIN:
                import ctypes
                for hwnd, _t in _windows_of(p.pid):
                    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)      # WM_CLOSE
            else:
                p.terminate()
            p.wait(8)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(5)
    logs.log.info("Online: primera configuración de Azahar %s", "creada" if cfg.exists() else "no creada")
    return cfg.exists()


def prepare_azahar(config: Config, ip: str, port: int, host: str = "") -> dict:
    """Deja Azahar listo para entrar en la sala. Devuelve qué se pudo hacer."""
    user_dir = config.data.get("azahar_user_dir", "")
    done = {"ini": False, "name": False, "name_value": other_name(online_name(config), host)}
    if not user_dir:
        return done
    ini = expand(user_dir) / "config" / "qt-config.ini"
    if ini.parent.parent.is_dir():
        set_values(ini, "UI", {
            "Multiplayer\\ip\\default": "false", "Multiplayer\\ip": ip,
            "Multiplayer\\port\\default": "false", "Multiplayer\\port": str(port),
            SHORTCUT_KEY + "\\default": "false", SHORTCUT_KEY: CONNECT_HOTKEY,
        })
        done["ini"] = True
    done["name"] = set_console_name(user_dir, done["name_value"])
    return done


# --- firewall -----------------------------------------------------------------------------------
def _rule_names(port: int) -> tuple[str, str, str]:
    return (f"PokeLauncher - sala Azahar ({port})",
            f"PokeLauncher - comprobacion ({port + PROBE_OFFSET})",
            "PokeLauncher - azahar-room")


def _direct_rule(port: int) -> str:
    return f"PokeLauncher - conexion directa ({port})"


def _netsh(*args) -> tuple[int, str]:
    try:
        p = subprocess.run(["netsh", "advfirewall", "firewall", *args], capture_output=True,
                           timeout=20, creationflags=_flags())
        return p.returncode, p.stdout.decode("oem" if IS_WIN else "utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def firewall_ready(port: int, room_exe: Path | None, direct: bool = False) -> bool:
    """¿Están ya las reglas del launcher para esta sala?"""
    if not IS_WIN:
        return True
    room_rule, probe_rule, prog_rule = _rule_names(port)
    if _netsh("show", "rule", f"name={room_rule}")[0] != 0:
        return False
    if _netsh("show", "rule", f"name={probe_rule}")[0] != 0:
        return False
    if room_exe:
        code, out = _netsh("show", "rule", f"name={prog_rule}", "verbose")
        if code != 0 or str(room_exe).lower() not in out.lower():
            return False
        if direct:
            code, out = _netsh("show", "rule", f"name={_direct_rule(port)}", "verbose")
            if code != 0 or str(room_exe).lower() not in out.lower():
                return False
    return True


def _run_elevated(script: str, timeout: int = 60) -> bool:
    """Ejecuta un .cmd como administrador (sale el aviso de Windows). True si lo aceptan."""
    import ctypes
    from ctypes import wintypes

    fd, path = tempfile.mkstemp(prefix="pokelauncher-", suffix=".cmd")
    # UTF-8 + chcp 65001: rutas con tildes o «ñ» (p. ej. la carpeta de usuario) llegan bien
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        fh.write("@echo off\r\nchcp 65001 >nul\r\n" + script.replace("\n", "\r\n") + "\r\n")

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                    ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR),
                    ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                    ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    try:
        ctypes.windll.ole32.CoInitializeEx(None, 0x2 | 0x4)   # por si lo llama un hilo
    except OSError:
        pass
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040                      # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = "cmd.exe"
    info.lpParameters = f'/c "{path}"'
    info.nShow = 0                               # SW_HIDE
    try:
        if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
            return False                         # canceló el aviso de Windows
        if info.hProcess:
            ctypes.windll.kernel32.WaitForSingleObject(info.hProcess, timeout * 1000)
            ctypes.windll.kernel32.CloseHandle(info.hProcess)
        return True
    finally:
        try:
            Path(path).unlink()
        except OSError:
            pass


def setup_firewall(port: int, room_exe: Path | None, direct: bool = False) -> bool:
    """Crea las reglas (pide permiso de administrador). Devuelve True si quedan puestas."""
    if not IS_WIN:
        return True
    room_rule, probe_rule, prog_rule = _rule_names(port)
    lines = [
        f'netsh advfirewall firewall delete rule name="{room_rule}" >nul 2>&1',
        f'netsh advfirewall firewall delete rule name="{probe_rule}" >nul 2>&1',
        f'netsh advfirewall firewall add rule name="{room_rule}" dir=in action=allow '
        f'protocol=UDP localport={port} remoteip={REMOTE_SCOPE} profile=any',
        f'netsh advfirewall firewall add rule name="{probe_rule}" dir=in action=allow '
        f'protocol=TCP localport={port + PROBE_OFFSET} remoteip={REMOTE_SCOPE} profile=any',
    ]
    if room_exe:
        # Si alguna vez se pulsó «Cancelar» en el aviso del firewall, Windows dejó reglas que
        # BLOQUEAN azahar-room y ganan a las de permitir: se quitan y se pone la buena.
        lines += [
            f'netsh advfirewall firewall delete rule name=all dir=in program="{room_exe}" >nul 2>&1',
            f'netsh advfirewall firewall delete rule name="{prog_rule}" >nul 2>&1',
            f'netsh advfirewall firewall add rule name="{prog_rule}" dir=in action=allow '
            f'program="{room_exe}" remoteip={REMOTE_SCOPE} profile=any',
        ]
        if direct:
            lines += [
                f'netsh advfirewall firewall delete rule name="{_direct_rule(port)}" >nul 2>&1',
                f'netsh advfirewall firewall add rule name="{_direct_rule(port)}" dir=in '
                f'action=allow program="{room_exe}" protocol=UDP localport={port} profile=any',
            ]
    launcher = _launcher_exe()
    if launcher:
        # El puerto de comprobación lo abre el propio launcher (Python portable): igual que con
        # azahar-room, se quitan bloqueos que pudiera haber dejado el aviso del firewall.
        lines += [
            f'netsh advfirewall firewall delete rule name=all dir=in program="{launcher}" >nul 2>&1',
            f'netsh advfirewall firewall add rule name="PokeLauncher - launcher" dir=in '
            f'action=allow program="{launcher}" protocol=TCP localport={port + PROBE_OFFSET} '
            f'remoteip={REMOTE_SCOPE} profile=any',
        ]
    ok = _run_elevated("\n".join(lines))
    ready = firewall_ready(port, room_exe, direct)
    logs.log.info("Firewall: reglas para el puerto %s %s", port,
                  "puestas" if ready else ("no puestas" if ok else "canceladas"))
    return ready


def _launcher_exe() -> Path | None:
    """El python(w).exe del launcher, solo si es el portable (no se tocan reglas de otro Python)."""
    from .config import APP_DIR
    exe = Path(sys.executable).resolve()
    try:
        exe.relative_to(APP_DIR.resolve())
    except ValueError:
        return None
    return exe


# --- Radmin VPN -------------------------------------------------------------------------------
def radmin_installed() -> bool:
    return RADMIN_GUI.exists() if IS_WIN else False


def radmin_running() -> bool:
    if not IS_WIN:
        return False
    from . import procs
    return bool(procs.find(exe=RADMIN_GUI))


def open_radmin() -> int | None:
    if not radmin_installed():
        return None
    try:
        return subprocess.Popen([str(RADMIN_GUI)]).pid
    except OSError:
        return None


def _signature_ok(path: Path) -> bool:
    cmd = ("$s = Get-AuthenticodeSignature -LiteralPath $env:PL_FILE; "
           "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject } else { 'INVALID:' + $s.Status }")
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, timeout=60, creationflags=_flags(),
                           env={**os.environ, "PL_FILE": str(path)})
        out = p.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return False
    logs.log.info("Radmin: firma del instalador: %s", out.strip()[:200])
    return RADMIN_SIGNER.lower() in out.lower() and "INVALID" not in out


def install_radmin(progress=None) -> tuple[bool, str]:
    """Descarga el instalador oficial, comprueba su firma y lo instala (pide permiso)."""
    if not IS_WIN:
        return False, "Solo en Windows."
    target = Path(tempfile.gettempdir()) / Path(RADMIN_URL).name
    try:
        if progress:
            progress("Descargando Radmin VPN…")
        req = urllib.request.Request(RADMIN_URL, headers={"User-Agent": "PokeLauncher"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(target, "wb") as fh:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                fh.write(chunk)
    except OSError as e:
        logs.log.warning("Radmin: no se pudo descargar: %s", e)
        return False, "download"
    if progress:
        progress("Comprobando el instalador…")
    if not _signature_ok(target):
        target.unlink(missing_ok=True)
        return False, "El instalador descargado no está firmado por Famatech: no se instala."
    if progress:
        progress("Instalando Radmin VPN (acepta el aviso de Windows)…")
    accepted = _run_elevated(f'"{target}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-', timeout=300)
    target.unlink(missing_ok=True)
    if not accepted:
        return False, "Has cancelado el aviso de permisos de Windows."
    for _ in range(20):
        if radmin_installed():
            return True, ""
        time.sleep(0.5)
    return False, "La instalación no ha terminado bien."


# --- comprobación de llegada ------------------------------------------------------------------
def probe(ip: str, port: int, timeout: float = 3.0) -> bool:
    """¿Llega este PC al launcher del anfitrión? (puerto de comprobación TCP)."""
    try:
        with socket.create_connection((ip, port + PROBE_OFFSET), timeout=timeout) as s:
            s.settimeout(timeout)
            return s.recv(32).startswith(PROBE_HELLO)
    except OSError:
        return False


# --- conectar Azahar a la sala (automatizando su ventana) ----------------------------------------
def auto_connect(pid: int, ip: str, port: int, password: str = "", timeout: float = 45.0) -> str:
    """Abre «Conectar a sala» en Azahar (proceso `pid`), escribe los datos y pulsa Conectar.

    Devuelve "ok", "error" (Azahar dijo que no pudo conectar), "dialog" (se abrió el diálogo
    pero hay que terminar a mano) o "manual" (no se pudo automatizar: hazlo a mano).
    """
    if not IS_WIN:
        return "manual"
    try:
        return _auto_connect(pid, ip, port, password, timeout)
    except Exception as e:  # noqa: BLE001 - si falla, se hace a mano
        logs.log.warning("Online: autoconexión de Azahar falló: %s", e)
        return "manual"


def _windows_of(pid: int) -> list[tuple[int, str]]:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid:
            return True
        style = user32.GetWindowLongW(hwnd, -16)
        if not style & 0x00C00000:               # WS_CAPTION: ventanas de verdad, no menús
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return found


def _focus(hwnd: int) -> bool:
    import ctypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                # SW_RESTORE
    if user32.GetForegroundWindow() == hwnd:
        return True
    # Windows solo deja cambiar de ventana al programa que ha mandado la última pulsación
    _send_keys([VK_NONE])
    fg = user32.GetForegroundWindow()
    cur = kernel32.GetCurrentThreadId()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    user32.AttachThreadInput(cur, fg_thread, True)
    user32.AttachThreadInput(cur, target_thread, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(cur, target_thread, False)
    user32.AttachThreadInput(cur, fg_thread, False)
    time.sleep(0.25)
    return user32.GetForegroundWindow() == hwnd


def connect_keys(ip: str, port: int, password: str) -> list[tuple[int, bool, bool]]:
    """Las teclas que rellenan «Conexión directa» y pulsan Conectar: [(código, soltar, es letra)].

    El foco empieza en la dirección y sigue por puerto, nombre y contraseña. Cada campo se vacía antes
    de escribir: si estabas jugando con el teclado, se había colado alguna letra (la A es un botón) y
    Azahar decía que la IP no era válida."""
    def tap(*vks):
        return [(v, False, False) for v in vks] + [(v, True, False) for v in reversed(vks)]

    def fill(text):
        out = tap(VK_CONTROL, VK_A) + tap(VK_DELETE)
        for ch in text:
            out += [(ord(ch), False, True), (ord(ch), True, True)]
        return out
    return (fill(ip) + tap(VK_TAB) + fill(str(port)) + tap(VK_TAB) + tap(VK_TAB) + fill(password)
            + tap(VK_RETURN))


def _send_sequence(keys: list[tuple[int, bool, bool]]):
    """Manda las teclas en una sola llamada: Windows no deja que se cuele otra pulsación en medio.
    Las letras no dependen del teclado ni de Bloq Mayús."""
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    seq = []
    for code, up, text in keys:
        i = INPUT(type=1)
        flags = 0x0002 if up else 0
        i.ki = KEYBDINPUT(0, code, flags | 0x0004, 0, 0) if text else KEYBDINPUT(code, 0, flags, 0, 0)
        seq.append(i)
    arr = (INPUT * len(seq))(*seq)
    ctypes.windll.user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT))


def _send_keys(vks: list[int]):
    """Un atajo: pulsa las teclas en orden y las suelta al revés."""
    _send_sequence([(v, False, False) for v in vks] + [(v, True, False) for v in reversed(vks)])


VK_TAB, VK_A, VK_DELETE, VK_NONE = 0x09, 0x41, 0x2E, 0xE8      # VK_NONE: sin asignar, no hace nada
VK_CONTROL, VK_MENU, VK_SHIFT, VK_RETURN, VK_J = 0x11, 0x12, 0x10, 0x0D, 0x4A


def other_name(name: str, taken: str) -> str:
    """Tu nombre en la sala: si el anfitrión se llama igual, la sala no te deja entrar y se cambia el tuyo."""
    return name if name.casefold() != (taken or "").casefold() else name[:9].rstrip() + "2"


def _main_window(wins: list[tuple[int, str]]) -> int | None:
    """La ventana de Azahar, no un aviso suyo que también se titule así: la que lleva la versión."""
    named = [w for w in wins if "azahar" in w[1].lower()]
    return next((h for h, t in named if re.search(r"\d", t)), named[0][0] if named else None)


def _connect_dialog(wins: list[tuple[int, str]], before: set[int]) -> int | None:
    """«Conexión directa» (o «Direct Connect»). En otro idioma, la ventana que haya salido nueva."""
    return next((h for h, t in wins if "direct" in t.lower()),
                next((h for h, _t in wins if h not in before), None))


def _auto_connect(pid: int, ip: str, port: int, password: str, timeout: float) -> str:
    deadline = time.time() + timeout
    main = None
    while time.time() < deadline:
        main = _main_window(_windows_of(pid))
        if main:
            break
        time.sleep(0.5)
    if not main:
        logs.log.info("Online: no aparece la ventana de Azahar")
        return "manual"
    time.sleep(2.0)                              # que termine de abrirse
    before = {h for h, _ in _windows_of(pid)}
    dialog, tries = _connect_dialog(_windows_of(pid), before), 0
    # Se insiste hasta que se acabe el tiempo: otra ventana puede tener el foco un rato, y en un PC lento
    # el diálogo tarda. También vale si lo abre el jugador
    while time.time() < deadline and not dialog:
        if _focus(main):
            tries += 1
            _send_keys([VK_CONTROL, VK_MENU, VK_SHIFT, VK_J])
        for _ in range(16):
            time.sleep(0.25)
            dialog = _connect_dialog(_windows_of(pid), before)
            if dialog:
                break
    if not dialog:
        logs.log.info("Online: no se abre «Conectar a sala» (%s intentos con Azahar delante)", tries)
        return "manual"
    wrong = False
    for attempt in range(3):
        if dialog not in dict(_windows_of(pid)):
            return "ok" if attempt else "dialog"
        if not _focus(dialog):
            logs.log.info("Online: Windows no deja poner delante «Conectar a sala» (%s)", attempt + 1)
            time.sleep(1.0)
            continue
        _send_sequence(connect_keys(ip, port, password))
        # Si se conecta, el diálogo se cierra y se abre la ventana de la sala (su chat);
        # si no, Azahar enseña un mensaje «Error»
        end = time.time() + 12
        while time.time() < end:
            time.sleep(0.4)
            current = dict(_windows_of(pid))
            extra = {h: t for h, t in current.items() if h not in before and h != dialog}
            failed = next((h for h, t in extra.items() if t.strip().lower().startswith("error")), None)
            if failed:
                logs.log.info("Online: Azahar no ha podido entrar (%s)", attempt + 1)
                if wrong or not _focus(failed):
                    return "error"
                wrong = True                     # una vez se repite: pudo perderse alguna tecla
                _send_keys([VK_RETURN])
                time.sleep(1.0)
                break
            if dialog not in current:
                return "ok"
    return "dialog"
