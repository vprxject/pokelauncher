"""Control de los procesos que abre el launcher.

- `adopt(pid)` mete un proceso (emulador, sala de Azahar, randomizer, Radmin…) en un
  «Job Object» de Windows con KILL_ON_JOB_CLOSE: si el launcher se cierra de golpe, se
  cuelga o lo matas desde el Administrador de tareas, Windows cierra también esos procesos
  y sus hijos. Nada se queda colgando.
- `close_gracefully(proc)` cierra un QProcess como si pulsaras la X (WM_CLOSE), para que
  el emulador guarde, y si no responde lo mata.
- `find(...)` / `kill_pids(...)` buscan procesos por ruta del .exe (huérfanos de una
  sesión anterior, Radmin VPN).

Fuera de Windows todo es no-op salvo lo que se puede hacer con QProcess.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    PROCESS_TERMINATE = 0x0001
    PROCESS_SET_QUOTA = 0x0100
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x0800
    JobObjectExtendedLimitInformation = 9
    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]


# --- Job Object -----------------------------------------------------------------------
_job = None


def _get_job():
    """Crea (una vez) el Job que mata a sus procesos cuando el launcher termina."""
    global _job
    if _job is None and IS_WINDOWS:
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                                                 | JOB_OBJECT_LIMIT_BREAKAWAY_OK)
        if not _k32.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                            ctypes.byref(info), ctypes.sizeof(info)):
            _k32.CloseHandle(job)
            return None
        _job = job          # el handle vive hasta que muere el launcher: no se cierra
    return _job


def adopt(pid: int | None) -> bool:
    """Ata el proceso `pid` (y los hijos que cree a partir de ahora) a la vida del launcher."""
    if not IS_WINDOWS or not pid:
        return False
    job = _get_job()
    if not job:
        return False
    h = _k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
    if not h:
        return False
    try:
        return bool(_k32.AssignProcessToJobObject(job, h))
    finally:
        _k32.CloseHandle(h)


# --- cierre de QProcess ------------------------------------------------------------------
def close_gracefully(proc, timeout_ms: int = 8000) -> bool:
    """Cierra un QProcess pidiéndoselo (WM_CLOSE en Windows) y, si no responde, lo mata.
    Devuelve True si se cerró por las buenas."""
    from PySide6.QtCore import QProcess
    if proc is None or proc.state() == QProcess.NotRunning:
        return True
    proc.terminate()
    if proc.waitForFinished(timeout_ms):
        return True
    proc.kill()
    proc.waitForFinished(3000)
    return False


# --- búsqueda de procesos por ruta ---------------------------------------------------------
def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _image_path(pid: int) -> str | None:
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        _k32.CloseHandle(h)


def list_processes() -> list[tuple[int, str, str | None]]:
    """[(pid, nombre del .exe, ruta completa o None si no se puede leer)]"""
    if not IS_WINDOWS:
        return []
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []
    out = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            pid = entry.th32ProcessID
            if pid and pid != os.getpid():
                out.append((pid, entry.szExeFile, _image_path(pid)))
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return out


def parents() -> dict[int, int]:
    """{pid: pid del que lo abrió} de todos los procesos."""
    if not IS_WINDOWS:
        return {}
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return {}
    out = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            out[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return out


def find(under: Path | None = None, exe: Path | None = None, processes=None) -> list[tuple[int, str]]:
    """Procesos cuyo .exe está dentro de la carpeta `under` o es exactamente `exe`.
    Devuelve [(pid, ruta)]. `processes` permite inyectar la lista (pruebas)."""
    procs = list_processes() if processes is None else processes
    base = _norm(under) + os.sep if under else None
    target = _norm(exe) if exe else None
    found = []
    for pid, _name, path in procs:
        if not path:
            continue
        n = _norm(path)
        if (base and n.startswith(base)) or (target and n == target):
            found.append((pid, path))
    return found


def find_any(folders, processes=None) -> list[tuple[int, str]]:
    """Como `find`, para varias carpetas a la vez y sin repetir procesos."""
    procs = list_processes() if processes is None else processes
    seen, out = set(), []
    for folder in folders:
        for pid, path in find(under=folder, processes=procs):
            if pid not in seen:
                seen.add(pid)
                out.append((pid, path))
    return out


def kill_pids(pids) -> int:
    """Mata los procesos indicados. Devuelve cuántos se han podido cerrar."""
    if not IS_WINDOWS:
        return 0
    n = 0
    for pid in pids:
        h = _k32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
        if h:
            try:
                n += bool(_k32.TerminateProcess(h, 1))
            finally:
                _k32.CloseHandle(h)
    return n
