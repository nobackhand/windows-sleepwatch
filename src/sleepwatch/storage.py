"""What SleepWatch keeps on this computer: one small file with the last result.

The report from Windows contains the computer's name and battery serial numbers. It
exists only for a moment: as soon as it is read, it is overwritten with the few
values that SleepWatch shows, and that becomes the saved result. There is no log.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .report import Battery, Blocker, Charge, Event, Report, ReportError, Session, read_report
from .windows import make_report

FOLDER_FOR_PEOPLE = r"%LOCALAPPDATA%\SleepWatch"  # shown instead of the real path, which contains the account name
_VERSION = 1


def data_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "SleepWatch"


def _raw_file() -> Path:
    return data_folder() / "report-from-windows.xml"


def _saved_file() -> Path:
    return data_folder() / "last-result.json"


def new_report(window: int = 0) -> Report:
    """Ask Windows for a report, read it, and keep only what is needed."""
    raw = _raw_file()
    try:
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(b"")
    except OSError as error:
        raise ReportError("SleepWatch could not write to its folder.",
                          f"{error.strerror}. The folder is {FOLDER_FOR_PEOPLE}.") from None
    try:
        make_report(raw, window)
        report = read_report(raw)
    except BaseException:
        blank_raw_file()
        raise
    try:
        raw.write_text(to_json(report), encoding="utf-8")
        os.replace(raw, _saved_file())
    except OSError:
        blank_raw_file()  # the result is shown all the same, it is just not kept
    return report


def blank_raw_file() -> None:
    """Empty a report that was left behind, for example after a power cut."""
    try:
        if _raw_file().stat().st_size:
            _raw_file().write_bytes(b"")
    except OSError:
        pass


def saved_report() -> tuple[Report, datetime] | None:
    """The last result and when it was made; None if there is none that can be used."""
    try:
        text = _saved_file().read_text(encoding="utf-8")
        return from_json(text), datetime.fromtimestamp(_saved_file().stat().st_mtime)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def to_json(report: Report) -> str:
    return json.dumps({"version": _VERSION, **asdict(report)}, default=datetime.isoformat)


def from_json(text: str) -> Report:
    data = json.loads(text)
    if data.pop("version") != _VERSION:
        raise ValueError("saved by another version")

    def build(kind: type, values: dict) -> object:
        times = {key: datetime.fromisoformat(values[key]) for key in ("start", "end") if key in values}
        return kind(**{**values, **times})

    for session in data["sessions"]:
        session["blockers"] = [Blocker(**blocker) for blocker in session["blockers"]]
    data["sessions"] = [build(Session, item) for item in data["sessions"]]
    data["events"] = [build(Event, item) for item in data["events"]]
    data["charges"] = [build(Charge, item) for item in data["charges"]]
    data["battery"] = Battery(**data["battery"]) if data["battery"] else None
    return Report(**data)
