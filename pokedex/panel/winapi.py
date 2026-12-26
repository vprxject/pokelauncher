"""Lo que el panel necesita de Windows para acompañar a la ventana de otro programa.

Solo mira y mueve ventanas: no toca el proceso del emulador ni su memoria. Las medidas son
píxeles físicos y descuentan el borde invisible que Windows 10/11 añade a cada ventana.
Fuera de Windows el módulo se puede importar, pero `AVAILABLE` es False.
"""
from __future__ import annotations

import functools
import sys
import threading

from .sizes import Rect

AVAILABLE = sys.platform == "win32"

EVENT_FOREGROUND = 0x0003
EVENT_MOVESIZE_START = 0x000A
EVENT_MOVESIZE_END = 0x000B
EVENT_MINIMIZE_START = 0x0016
EVENT_MINIMIZE_END = 0x0017
EVENT_DESTROY = 0x8001
EVENT_SHOW = 0x8002
EVENT_HIDE = 0x8003
EVENT_LOCATION = 0x800B

if AVAILABLE:
    import ctypes
    from ctypes import wintypes

    from .. import procs

    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwm = ctypes.WinDLL("dwmapi")
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    LONG_PTR = ctypes.c_ssize_t
    ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
                                      wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    def _sig(lib, name, res, *args):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, list(args)
        return fn

    _H, _B, _I, _U = wintypes.HWND, wintypes.BOOL, ctypes.c_int, wintypes.UINT
    _PRECT = ctypes.POINTER(wintypes.RECT)
    _EnumWindows = _sig(_u32, "EnumWindows", _B, ENUMPROC, wintypes.LPARAM)
    _EnumChildWindows = _sig(_u32, "EnumChildWindows", _B, _H, ENUMPROC, wintypes.LPARAM)
    _GetWindowThreadProcessId = _sig(_u32, "GetWindowThreadProcessId", wintypes.DWORD, _H,
                                     ctypes.POINTER(wintypes.DWORD))
    _GetWindow = _sig(_u32, "GetWindow", _H, _H, _U)
    _GetWindowRect = _sig(_u32, "GetWindowRect", _B, _H, _PRECT)
    _GetWindowLongPtrW = _sig(_u32, "GetWindowLongPtrW", LONG_PTR, _H, _I)
    _SetWindowLongPtrW = _sig(_u32, "SetWindowLongPtrW", LONG_PTR, _H, _I, LONG_PTR)
    _SetWindowPos = _sig(_u32, "SetWindowPos", _B, _H, _H, _I, _I, _I, _I, _U)
    _ShowWindowAsync = _sig(_u32, "ShowWindowAsync", _B, _H, _I)
    _IsWindow = _sig(_u32, "IsWindow", _B, _H)
    _IsWindowVisible = _sig(_u32, "IsWindowVisible", _B, _H)
    _IsIconic = _sig(_u32, "IsIconic", _B, _H)
    _IsZoomed = _sig(_u32, "IsZoomed", _B, _H)
    _GetClassNameW = _sig(_u32, "GetClassNameW", _I, _H, wintypes.LPWSTR, _I)
    _GetForegroundWindow = _sig(_u32, "GetForegroundWindow", _H)
    _SetForegroundWindow = _sig(_u32, "SetForegroundWindow", _B, _H)
    _PostMessageW = _sig(_u32, "PostMessageW", _B, _H, _U, wintypes.WPARAM, wintypes.LPARAM)
    _keybd_event = _sig(_u32, "keybd_event", None, wintypes.BYTE, wintypes.BYTE, wintypes.DWORD,
                        ctypes.c_size_t)
    _RegisterHotKey = _sig(_u32, "RegisterHotKey", _B, _H, _I, _U, _U)
    _UnregisterHotKey = _sig(_u32, "UnregisterHotKey", _B, _H, _I)
    _GetMessageW = _sig(_u32, "GetMessageW", _I, ctypes.POINTER(wintypes.MSG), _H, _U, _U)
    _PeekMessageW = _sig(_u32, "PeekMessageW", _B, ctypes.POINTER(wintypes.MSG), _H, _U, _U, _U)
    _PostThreadMessageW = _sig(_u32, "PostThreadMessageW", _B, wintypes.DWORD, _U, wintypes.WPARAM,
                               wintypes.LPARAM)
    _GetCurrentThreadId = _sig(_k32, "GetCurrentThreadId", wintypes.DWORD)
    _MonitorFromWindow = _sig(_u32, "MonitorFromWindow", wintypes.HANDLE, _H, wintypes.DWORD)
    _GetMonitorInfoW = _sig(_u32, "GetMonitorInfoW", _B, wintypes.HANDLE, ctypes.POINTER(MONITORINFO))
    _GetDpiForWindow = _sig(_u32, "GetDpiForWindow", _U, _H)
    _SetThreadDpiAwarenessContext = _sig(_u32, "SetThreadDpiAwarenessContext", ctypes.c_void_p,
                                         ctypes.c_void_p)
    _SetWinEventHook = _sig(_u32, "SetWinEventHook", wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                            wintypes.HANDLE, WINEVENTPROC, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD)
    _UnhookWinEvent = _sig(_u32, "UnhookWinEvent", _B, wintypes.HANDLE)
    _DwmGetWindowAttribute = _sig(_dwm, "DwmGetWindowAttribute", ctypes.c_long, _H, wintypes.DWORD,
                                  wintypes.LPVOID, wintypes.DWORD)

GWL_STYLE, GWL_EXSTYLE, GW_HWNDNEXT, GW_OWNER = -16, -20, 2, 4
WS_CAPTION, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00C00000, 0x80, 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
SWP_NOOWNERZORDER, SWP_ASYNC = 0x200, 0x4000
SW_SHOWNOACTIVATE, SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE = 4, 6, 3, 9
WM_CLOSE, WM_QUIT, WM_HOTKEY, WM_APP = 0x0010, 0x0012, 0x0312, 0x8000
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2


def _physical(fn):
    """Que Windows hable en píxeles físicos dentro de `fn`.

    Qt atiende sus temporizadores desde una ventana interna que no conoce la escala, y ahí
    Windows «traduce» las medidas: con la pantalla al 150 % saldría todo a dos tercios."""
    @functools.wraps(fn)
    def inside(*args, **kw):
        before = _SetThreadDpiAwarenessContext(-4)        # PER_MONITOR_AWARE_V2
        try:
            return fn(*args, **kw)
        finally:
            if before:
                _SetThreadDpiAwarenessContext(before)
    return inside


def _rect(r) -> Rect:
    return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)


@_physical
def _raw_rect(hwnd: int) -> Rect:
    r = wintypes.RECT()
    _GetWindowRect(hwnd, ctypes.byref(r))
    return _rect(r)


@_physical
def frame(hwnd: int) -> Rect:
    """La ventana tal y como se ve, sin el borde invisible."""
    r = wintypes.RECT()
    if _DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0 and r.right > r.left:
        return _rect(r)
    return _raw_rect(hwnd)


@_physical
def move(hwnd: int, to: Rect, keep_size: bool = False, wait: bool = False):
    """Coloca la ventana para que lo que se ve ocupe `to`. Nunca le da el foco.

    Sin `wait` no se espera a que responda: un emulador atascado no bloquea al launcher."""
    raw, seen = _raw_rect(hwnd), frame(hwnd)
    flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER | (0 if wait else SWP_ASYNC)
    _SetWindowPos(hwnd, None, to.x - (seen.x - raw.x), to.y - (seen.y - raw.y),
                  to.w + raw.w - seen.w, to.h + raw.h - seen.h,
                  flags | (SWP_NOSIZE if keep_size else 0))


@_physical
def stack_behind(hwnd: int, front: int):
    """Pone `hwnd` justo detrás de `front`: al traer una al frente, viene la otra."""
    _SetWindowPos(hwnd, front, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                  | SWP_NOOWNERZORDER | SWP_ASYNC)


@_physical
def raise_stack(front: int, *behind: int):
    """Modo inmersivo: `front` por encima de todo (también de la barra de tareas) y, justo
    detrás y en ese orden, las demás."""
    flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_ASYNC
    for hwnd in (*reversed(behind), front):          # cada una se pone encima de la anterior
        _SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)


def is_above(front: int, hwnd: int) -> bool:
    """Si `front` tapa a `hwnd` (está antes en el orden de las ventanas)."""
    for _ in range(2000):
        front = _GetWindow(front, GW_HWNDNEXT)
        if not front or front == hwnd:
            return bool(front)
    return False


def lower(hwnd: int):
    """Deja de estar por encima de todo (final del modo inmersivo)."""
    _SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                  | SWP_NOOWNERZORDER | SWP_ASYNC)


def _windows(enum) -> list[int]:
    found: list[int] = []

    @ENUMPROC
    def each(hwnd, _):
        found.append(hwnd)
        return True
    enum(each)
    return found


def owner_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    _GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    _GetClassNameW(hwnd, buf, 128)
    return buf.value


def family(pid: int) -> set[int]:
    """El proceso y los que haya abierto él (por si el emulador se relanza a sí mismo)."""
    parents = procs.parents()
    found, grew = {pid}, True
    while grew:
        more = {child for child, parent in parents.items() if parent in found} - found
        found |= more
        grew = bool(more)
    return found


@_physical
def main_window(pids: set[int]) -> int | None:
    """La ventana principal de esos procesos: la más grande que no sea un aviso ni un diálogo."""
    best, area = None, 0
    for hwnd in _windows(lambda cb: _EnumWindows(cb, 0)):
        if owner_pid(hwnd) not in pids or not _IsWindowVisible(hwnd) or _GetWindow(hwnd, GW_OWNER):
            continue
        if _GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            continue
        if class_name(hwnd) in ("#32770", "ConsoleWindowClass"):
            continue
        if _IsIconic(hwnd):
            return hwnd
        r = _raw_rect(hwnd)
        if r.w >= 160 and r.h >= 140 and r.w * r.h > area:
            best, area = hwnd, r.w * r.h
    return best


@_physical
def picture(hwnd: int) -> tuple[int, Rect] | None:
    """La parte donde el emulador dibuja el juego: su ventana hija visible más grande."""
    best, area = None, 0
    for child in _windows(lambda cb: _EnumChildWindows(hwnd, cb, 0)):
        if _IsWindowVisible(child):
            r = _raw_rect(child)
            if r.w * r.h > area:
                best, area = (child, r), r.w * r.h
    return best


def exists(hwnd: int) -> bool:
    return bool(_IsWindow(hwnd))


def visible(hwnd: int) -> bool:
    return bool(_IsWindowVisible(hwnd))


def minimized(hwnd: int) -> bool:
    return bool(_IsIconic(hwnd))


def maximized(hwnd: int) -> bool:
    return bool(_IsZoomed(hwnd))


@_physical
def _monitor(hwnd: int) -> MONITORINFO:
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    _GetMonitorInfoW(_MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    return info


def work_area(hwnd: int) -> Rect:
    return _rect(_monitor(hwnd).rcWork)


def monitor_area(hwnd: int) -> Rect:
    """El monitor entero, con la barra de tareas."""
    return _rect(_monitor(hwnd).rcMonitor)


@_physical
def fullscreen(hwnd: int) -> bool:
    """Tapa el monitor entero y no tiene barra de título."""
    if _GetWindowLongPtrW(hwnd, GWL_STYLE) & WS_CAPTION == WS_CAPTION:
        return False
    m, r = _rect(_monitor(hwnd).rcMonitor), _raw_rect(hwnd)
    return r.x <= m.x and r.y <= m.y and r.right >= m.right and r.bottom >= m.bottom


@_physical
def dpi(hwnd: int) -> float:
    return (_GetDpiForWindow(hwnd) or 96) / 96


def foreground() -> int:
    return _GetForegroundWindow() or 0


def give_focus(hwnd: int):
    _SetForegroundWindow(hwnd)


def allow_focus(hwnd: int, on: bool):
    """Con `on` a False, los clics en la ventana funcionan pero el teclado se queda donde estaba."""
    ex = _GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    _SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE if on else ex | WS_EX_NOACTIVATE)


def show(hwnd: int, how: int):
    _ShowWindowAsync(hwnd, how)


def press(*keys: int):
    """Pulsa una combinación en la ventana que tenga el teclado (solo para las pruebas)."""
    for k in keys:
        _keybd_event(k, 0, 0, 0)
    for k in reversed(keys):
        _keybd_event(k, 0, 2, 0)


def ask_to_close(hwnd: int):
    _PostMessageW(hwnd, WM_CLOSE, 0, 0)


class Watcher:
    """Avisa de lo que le pasa a las ventanas de un proceso, sin meter nada dentro de él."""

    def __init__(self, pid: int, callback):
        @WINEVENTPROC
        def heard(_hook, event, hwnd, obj, _child, _thread, _time):
            if obj == 0 and hwnd:          # la ventana en sí, no sus botones o el cursor
                callback(event, hwnd)
        self._heard = heard                # Windows no guarda la referencia: hay que hacerlo aquí
        self._hooks = [h for h in (
            _SetWinEventHook(a, b, None, heard, pid, 0, 0)
            for a, b in ((EVENT_FOREGROUND, EVENT_FOREGROUND),
                         (EVENT_MOVESIZE_START, EVENT_MOVESIZE_END),
                         (EVENT_MINIMIZE_START, EVENT_MINIMIZE_END),
                         (EVENT_DESTROY, EVENT_HIDE),
                         (EVENT_LOCATION, EVENT_LOCATION))) if h]

    def stop(self):
        for h in self._hooks:
            _UnhookWinEvent(h)
        self._hooks = []


class HotKey(threading.Thread):
    """Un atajo que funciona aunque el teclado lo tenga el emulador.

    Solo se reserva mientras `set(True)`: con el juego detrás, la combinación queda libre para
    los demás programas. Vive en un hilo propio porque Windows avisa por la cola de mensajes
    de quien lo pide."""

    def __init__(self, mods: int, key: int, pressed):
        super().__init__(daemon=True, name="atajo-panel")
        self._mods, self._key, self._pressed = mods, key, pressed
        self._id = 0
        self._ready = threading.Event()
        self.on = False
        self.start()
        self._ready.wait(2)

    def run(self):
        msg = wintypes.MSG()
        _PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)       # crea la cola de este hilo
        self._id = _GetCurrentThreadId()
        self._ready.set()
        while _GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self._pressed()
            elif msg.message == WM_APP:
                if msg.wParam:
                    _RegisterHotKey(None, 1, self._mods | 0x4000, self._key)   # sin repetición
                else:
                    _UnregisterHotKey(None, 1)
        _UnregisterHotKey(None, 1)

    def set(self, on: bool):
        if on != self.on:
            self.on = on
            _PostThreadMessageW(self._id, WM_APP, int(on), 0)

    def stop(self):
        _PostThreadMessageW(self._id, WM_QUIT, 0, 0)
