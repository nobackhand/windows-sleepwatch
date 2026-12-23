"""The only part that talks to Windows: it asks for one sleep report.

Only administrators may read the sleep report. So Windows is asked to run one of
its own programs, powercfg.exe, with administrator rights. SleepWatch itself never
gets those rights. No command prompt or PowerShell is involved.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path

from .report import ReportError

DAYS = 28  # the longest period powercfg accepts
TIMEOUT = 180  # seconds


class PermissionRefused(Exception):
    """The user answered No to the question of Windows. That is fine."""


def powercfg_arguments(destination: Path) -> list[str]:
    return ["/sleepstudy", "/xml", "/duration", str(DAYS), "/output", str(destination)]


def make_report(destination: Path, window: int = 0) -> None:
    """Let Windows write its sleep report to `destination`. Waits until it is done."""
    if sys.platform != "win32":
        raise ReportError("This computer does not run Windows.",
                          "Only Windows keeps a sleep report. You can look at the example, or open a report "
                          "that was made on a Windows laptop.")
    code = _run_as_administrator("powercfg.exe", powercfg_arguments(destination), window)
    if code != 0:
        raise ReportError("Windows could not make the sleep report.",
                          f"Its tool powercfg stopped with code {code}. Some computers do not support this report.")


if sys.platform == "win32":
    from ctypes import wintypes

    class _ShellExecuteInfo(ctypes.Structure):
        """SHELLEXECUTEINFOW, as described in the Windows documentation."""

        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    _KEEP_PROCESS = 0x00000040  # SEE_MASK_NOCLOSEPROCESS: we want to wait for it
    _NO_ERROR_BOX = 0x00000400  # SEE_MASK_FLAG_NO_UI: we explain errors ourselves
    _NO_ASYNC = 0x00000100  # SEE_MASK_NOASYNC: needed on a thread without a message loop
    _HIDDEN = 0  # SW_HIDE
    _CANCELLED = 1223  # ERROR_CANCELLED: the user said No
    _FINISHED = 0  # WAIT_OBJECT_0
    _COM_MODE = 0x2 | 0x4  # COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE, as Windows advises

    def _run_as_administrator(program: str, arguments: list[str], window: int) -> int:
        """Run a program from the Windows system folder and return its exit code."""
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfo)]
        shell32.ShellExecuteExW.restype = wintypes.BOOL
        kernel32.GetSystemDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        folder = ctypes.create_unicode_buffer(260)
        kernel32.GetSystemDirectoryW(folder, len(folder))

        info = _ShellExecuteInfo()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = _KEEP_PROCESS | _NO_ERROR_BOX | _NO_ASYNC
        info.hwnd = window or None
        info.lpVerb = "runas"  # this makes Windows ask for permission
        info.lpFile = f"{folder.value}\\{program}"
        info.lpParameters = subprocess.list2cmdline(arguments)  # quotes a path with spaces
        info.lpDirectory = folder.value
        info.nShow = _HIDDEN

        com_ready = ole32.CoInitializeEx(None, _COM_MODE) >= 0
        started = shell32.ShellExecuteExW(ctypes.byref(info))
        error = ctypes.get_last_error()
        if com_ready:
            ole32.CoUninitialize()
        if not started:
            if error == _CANCELLED:
                raise PermissionRefused
            raise ReportError("Windows could not start its report tool.", ctypes.FormatError(error))
        try:
            if kernel32.WaitForSingleObject(info.hProcess, TIMEOUT * 1000) != _FINISHED:
                raise ReportError("Windows is taking too long.",
                                  "The report was not ready after three minutes. Please try again later.")
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
            return code.value
        finally:
            kernel32.CloseHandle(info.hProcess)
