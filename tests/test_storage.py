"""What stays on the computer, and the request to Windows."""

import os
import sys
from pathlib import Path

import pytest
import samples
from sleepwatch import storage, windows
from sleepwatch.report import Report, ReportError, parse_report


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path / "SleepWatch"


def windows_writes(monkeypatch, text):
    monkeypatch.setattr(storage, "make_report", lambda path, window: path.write_text(text, encoding="utf-8"))


@pytest.mark.parametrize("name", samples.ALL_GOOD_FILES)
def test_saved_result_is_complete(name):
    report = parse_report(samples.ALL_GOOD_FILES[name].encode())
    assert storage.from_json(storage.to_json(report)) == report


def test_the_raw_report_does_not_stay(folder, monkeypatch):
    windows_writes(monkeypatch, samples.ATTRIBUTES)
    report = storage.new_report()
    assert [path.name for path in folder.iterdir()] == ["last-result.json"]
    text = (folder / "last-result.json").read_text(encoding="utf-8")
    for secret in ("MADE-UP-NAME", "MADE-UP-SERIAL", "MADEUPSERIAL", "Fabrikam\""):
        assert secret not in text
    assert storage.saved_report()[0] == report


def test_a_failed_request_keeps_the_last_result(folder, monkeypatch):
    windows_writes(monkeypatch, samples.ATTRIBUTES)
    storage.new_report()
    windows_writes(monkeypatch, samples.ATTRIBUTES[:700])
    with pytest.raises(ReportError):
        storage.new_report()
    assert (folder / "report-from-windows.xml").read_bytes() == b""
    assert len(storage.saved_report()[0].sessions) == 2


def test_a_refusal_is_passed_on(monkeypatch):
    def refuse(path, window):
        raise windows.PermissionRefused

    monkeypatch.setattr(storage, "make_report", refuse)
    with pytest.raises(windows.PermissionRefused):
        storage.new_report()


def test_a_report_left_behind_is_emptied(folder):
    folder.mkdir()
    (folder / "report-from-windows.xml").write_text("MADE-UP-NAME")
    storage.blank_raw_file()
    assert (folder / "report-from-windows.xml").read_bytes() == b""


@pytest.mark.parametrize("text", ["", "{", "[]", "null", '{"version": 99}', '{"version": 1}', '{"version": 1, "sessions": [1]}'])
def test_a_damaged_result_is_ignored(folder, text):
    assert storage.saved_report() is None
    folder.mkdir()
    (folder / "last-result.json").write_text(text)
    assert storage.saved_report() is None


def test_a_folder_that_cannot_be_made(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setenv("LOCALAPPDATA", str(blocker))
    with pytest.raises(ReportError, match="could not write"):
        storage.new_report()


def test_powercfg_is_asked_for_one_report_only(tmp_path):
    arguments = windows.powercfg_arguments(tmp_path / "a name with spaces.xml")
    assert arguments == ["/sleepstudy", "/xml", "/duration", "28", "/output", str(tmp_path / "a name with spaces.xml")]


@pytest.mark.skipif(sys.platform == "win32", reason="for other systems")
def test_other_systems_get_a_clear_message(tmp_path):
    with pytest.raises(ReportError, match="does not run Windows"):
        windows.make_report(tmp_path / "report.xml")


@pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("CI"), reason="asks Windows for permission")
def test_real_request_to_windows():
    """On the test machines of GitHub, which never ask for permission. They may not support the report."""
    try:
        assert isinstance(storage.new_report(), Report)
    except ReportError as error:
        assert error.title.startswith(("Windows could not make", "This report is empty"))


def test_nothing_in_the_program_can_send_data_or_change_settings():
    source = "".join(path.read_text(encoding="utf-8") for path in Path(storage.__file__).parent.glob("*.py"))
    for word in ("socket", "urllib", "requests", "http.client", "winreg", "os.system", "shell=True", "Popen",
                 "subprocess.run", "eval("):
        assert word not in source
