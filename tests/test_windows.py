"""The request for administrator rights, against a stand-in for Windows: what is asked, and what each answer means."""

import ctypes
import importlib
import sys
from pathlib import Path

import pytest

from sleepwatch import windows
from sleepwatch.report import ReportError


class FakeWindows:
    """Answers like shell32, kernel32 and ole32. Any other call would fail."""

    def __init__(self) -> None:
        self.started, self.error, self.waited, self.exit_code = True, 0, 0, 0
        self.asked: list[tuple] = []
        self.closed = 0
        for name in ("ShellExecuteExW", "GetSystemDirectoryW", "WaitForSingleObject", "GetExitCodeProcess",
                     "CloseHandle", "CoInitializeEx", "CoUninitialize"):
            method = getattr(self, "_" + name)
            setattr(self, name, lambda *arguments, method=method: method(*arguments))

    def _ShellExecuteExW(self, reference):
        info = reference._obj
        self.asked.append((info.lpVerb, info.lpFile, info.lpParameters, info.nShow))
        return self.started

    def _GetSystemDirectoryW(self, buffer, _size):
        buffer.value = r"C:\Windows\system32"

    def _WaitForSingleObject(self, _process, _milliseconds):
        return self.waited

    def _GetExitCodeProcess(self, _process, reference):
        reference._obj.value = self.exit_code

    def _CloseHandle(self, _process):
        self.closed += 1

    def _CoInitializeEx(self, _reserved, _mode):
        return 0

    def _CoUninitialize(self):
        pass


@pytest.fixture
def fake(monkeypatch):
    fake, before = FakeWindows(), dict(vars(windows))
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        patch.setattr(ctypes, "WinDLL", lambda name, **_: fake, raising=False)
        patch.setattr(ctypes, "get_last_error", lambda: fake.error, raising=False)
        patch.setattr(ctypes, "FormatError", lambda code: f"Error {code}.", raising=False)
        importlib.reload(windows)
        yield fake
    vars(windows).update(before)


def test_exactly_one_command_is_asked_for(fake):
    windows.make_report(Path("a folder") / "report.xml")
    path = str(Path("a folder") / "report.xml")
    assert fake.asked == [("runas", r"C:\Windows\system32\powercfg.exe",
                           f'/sleepstudy /xml /duration 28 /output "{path}"', 0)]
    assert fake.closed == 1


def test_no_is_an_answer(fake):
    fake.started, fake.error = False, 1223
    with pytest.raises(windows.PermissionRefused):
        windows.make_report(Path("report.xml"))
    assert len(fake.asked) == 1, "it does not ask again"


@pytest.mark.parametrize("change, title", [
    ({"started": False, "error": 5}, "could not start"),
    ({"exit_code": 1}, "could not make"),
    ({"waited": 258}, "taking too long"),
])
def test_other_problems_are_explained(fake, change, title):
    vars(fake).update(change)
    with pytest.raises(ReportError, match=title):
        windows.make_report(Path("report.xml"))
