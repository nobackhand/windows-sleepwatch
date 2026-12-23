"""Reads the sleep report that Windows writes with `powercfg /sleepstudy /xml`.

Windows has changed this format several times, so the reader looks for values by
name instead of expecting one fixed layout. Three layouts are known:

* `RecentUsageInstance` elements, with everything in attributes;
* `OsStateInstance` elements (Windows 11 24H2 and later), where the deep sleep
  times are kept in `OSStateRecord` children;
* elements such as `SleepSession`, with everything in child elements.

A value that is missing stays None. It is never turned into a zero, because
"Windows did not say" and "zero percent" mean very different things here.

The computer's name, serial numbers and account names are never read.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024  # real reports are a few megabytes at most
TICKS_PER_SECOND = 10_000_000  # Windows counts time in steps of 100 nanoseconds
SHORTEST_SESSION = 60  # seconds
LONGEST_SESSION = 60 * 86400

SLEEP, SCREEN_OFF, HIBERNATE = "sleep", "screen off", "hibernate"
ACTIVE, OFF, OTHER = "active", "off", "other"
RESTING = (SLEEP, SCREEN_OFF, HIBERNATE)


class ReportError(Exception):
    """A problem that is explained to the user: what happened, and what to do."""

    def __init__(self, title: str, advice: str) -> None:
        super().__init__(title)
        self.title = title
        self.advice = advice


@dataclass(frozen=True)
class Blocker:
    """A part of the computer that was busy while it should have been asleep."""

    name: str
    kind: str
    percent: float


@dataclass
class Session:
    """One stretch in which the computer rested: asleep, screen off or hibernating."""

    kind: str
    start: datetime
    seconds: float
    software_deep: float | None = None  # percent of the time ("SW DRIPS")
    hardware_deep: float | None = None  # percent of the time ("HW DRIPS")
    plugged_in: bool | None = None
    charge_start: float | None = None  # percent of a full battery
    charge_end: float | None = None
    lost_percent: float | None = None  # below zero when the battery was charged
    lost_mwh: float | None = None
    woken_by: str = ""
    network: bool | None = None  # stayed connected to the network while asleep
    blockers: list[Blocker] = field(default_factory=list)

    @property
    def end(self) -> datetime:
        return self.start + timedelta(seconds=self.seconds)


@dataclass
class Event:
    """Anything Windows recorded: in use, asleep, switched off."""

    kind: str
    start: datetime
    seconds: float

    @property
    def end(self) -> datetime:
        return self.start + timedelta(seconds=self.seconds)


@dataclass
class Charge:
    """The battery level (percent) at the start and end of a stretch of time."""

    start: datetime
    end: datetime
    start_percent: float
    end_percent: float
    plugged_in: bool


@dataclass
class Battery:
    design_mwh: float
    full_mwh: float
    cycles: int = 0


@dataclass
class Report:
    sessions: list[Session] = field(default_factory=list)  # oldest first
    events: list[Event] = field(default_factory=list)  # oldest first
    charges: list[Charge] = field(default_factory=list)  # oldest first
    battery: Battery | None = None
    modern_standby: bool | None = None  # None: the report does not say
    desktop: bool = False
    unreadable: int = 0  # entries that had to be skipped


# --- small helpers ----------------------------------------------------------


def _local_name(tag: object) -> str:
    """`{namespace}Name` -> `name`."""
    return str(tag).rpartition("}")[2].lower()


def _fields(element: ET.Element) -> dict[str, str]:
    """All values of an element, whether kept in attributes or in children."""
    values: dict[str, str] = {}
    for child in element:
        name = _local_name(child.tag)
        text = (child.text or "").strip()
        if text:
            values.setdefault(name, text)
        for key, value in child.attrib.items():
            key = _local_name(key)
            values.setdefault(f"{name}.{key}", value.strip())
            if key in ("percent", "value"):
                values.setdefault(name, value.strip())
    for key, value in element.attrib.items():
        if value.strip():
            values[_local_name(key)] = value.strip()
    return values


def _pick(values: dict[str, str], *names: str) -> str:
    for name in names:
        if values.get(name):
            return values[name]
    return ""


def _number(text: str) -> float | None:
    """A finite number, or None. Accepts `96.5`, `96,5` and `96.5 %`."""
    text = text.strip().rstrip("%").strip()
    if text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _percent(text: str) -> float | None:
    value = _number(text)
    if value is None or not -0.5 <= value <= 101:
        return None
    return min(max(value, 0.0), 100.0)


def _positive(text: str) -> float | None:
    value = _number(text)
    return value if value is not None and value > 0 else None


def _yes_no(text: str) -> bool | None:
    return {"1": True, "true": True, "0": False, "false": False}.get(text.strip().lower())


def _datetime(text: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    return value if 2000 <= value.year <= 2200 else None


def _start(values: dict[str, str]) -> datetime | None:
    """The local start time. A time that is only given in UTC is converted."""
    local = _datetime(_pick(values, "localtimestamp", "entrylocaltimestamp",
                            "starttime", "start", "begintime"))
    if local:
        return local.replace(tzinfo=None)
    utc = _datetime(_pick(values, "timestamp", "entrytimestamp"))
    if not utc:
        return None
    try:
        return (utc if utc.tzinfo else utc.replace(tzinfo=timezone.utc)).astimezone().replace(tzinfo=None)
    except (OSError, OverflowError, ValueError):
        return None


def clean_name(text: str) -> str:
    """A readable device name, without the part of a path that can hold a serial number."""
    text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text).split())
    if "\\" in text or re.match(r"[A-Z0-9_]+#", text):
        # BUS\DEVICE\INSTANCE or BUS#DEVICE#INSTANCE: the instance is often a serial number, so leave it out.
        parts = [part for part in re.split(r"[\\#]", text) if part not in ("", "?", ".", "??")] or [""]
        text = f"{parts[0]} device {parts[1]}" if len(parts) > 1 else parts[0]
    return text[:80] or "Unknown device"


# --- parts of the report ----------------------------------------------------

_WINDOWS_TAGS = {"recentusageinstance", "osstateinstance"}  # durations in ticks
_OTHER_TAGS = {"sleepsession", "session", "span", "scenario",
               "connectedstandbysession", "modernstandbysession"}  # durations in seconds
_BLOCKER_LISTS = {"activators", "topactivators", "topoffenders", "offenders", "fxactivators"}
_BLOCKER_ITEMS = {"activator", "offender", "fxactivator"}


def _kind(type_text: str, has_deep_sleep: bool) -> str:
    name = re.sub(r"[\s_-]", "", type_text.lower())
    if "hibernat" in name:
        return HIBERNATE
    if name == "3" or "screenoff" in name:
        return SCREEN_OFF
    if name in ("2", "cs", "ms") or any(w in name for w in ("standby", "sleep", "doze", "s0lowpower")):
        return SLEEP
    if "active" in name:
        return ACTIVE
    if any(word in name for word in ("shutdown", "boot", "poweroff", "bugcheck")):
        return OFF
    # An unknown (perhaps translated) word that still comes with deep sleep times.
    return SLEEP if has_deep_sleep else OTHER


def _blockers(element: ET.Element, seconds: float) -> list[Blocker]:
    found = []
    for group in element:
        if _local_name(group.tag) not in _BLOCKER_LISTS:
            continue
        for item in group:
            if _local_name(item.tag) not in _BLOCKER_ITEMS:
                continue
            values = _fields(item)
            percent = _percent(_pick(values, "activepercent", "percent"))
            if percent is None:
                busy = _positive(_pick(values, "activetime", "activeduration"))
                percent = min(busy / TICKS_PER_SECOND / seconds * 100, 100.0) if busy else 0.0
            found.append(Blocker(
                clean_name(_pick(values, "friendlyname", "name", "description", "instancepath")),
                clean_name(_pick(values, "type", "devicetype", "category") or "Other"),
                percent,
            ))
    return sorted(found, key=lambda blocker: -blocker.percent)


def _seconds(tag: str, values: dict[str, str], start: datetime) -> float | None:
    raw = _number(_pick(values, "duration", "durationinseconds", "totalduration"))
    if raw:
        return raw / TICKS_PER_SECOND if tag in _WINDOWS_TAGS else raw
    end = _datetime(_pick(values, "exitlocaltimestamp", "endtime", "end", "finishtime"))
    if end:
        return (end.replace(tzinfo=None) - start).total_seconds()
    return raw


def _read_entry(element: ET.Element, tag: str, full_mwh: float | None) -> Session | Event | None:
    """One entry of the report; None if it is damaged."""
    values = _fields(element)
    records = {}
    for child in element.iter():
        if _local_name(child.tag) == "osstaterecord":
            record = _fields(child)
            records[record.get("name", "").lower()] = record.get("value", "")

    start = _start(values)
    if start is None:
        return None
    seconds = _seconds(tag, values, start)
    if seconds is None or not 0 <= seconds <= LONGEST_SESSION:
        return None

    kind = _kind(_pick(values, "type", "sessiontype", "scenariotype"), "sw drips time" in records)
    if kind not in RESTING:
        return Event(kind, start, seconds)

    def deep(prefix: str, word: str) -> float | None:
        percent = _percent(_pick(
            values, f"{prefix}dripspercent", f"{prefix}drippercent", f"{prefix}lowpowerpercent",
            f"{prefix}lowpowerstate", f"{prefix}drips", f"{prefix}lpiresidencypercent",
            f"{word}dripspercent"))
        if percent is None and seconds:
            ticks = _number(records.get(f"{prefix} drips time", ""))
            if ticks is not None:
                percent = _percent(str(ticks / TICKS_PER_SECOND / seconds * 100))
        return percent

    full = _positive(_pick(values, "entryfullcapacity", "fullchargecapacity")) or full_mwh
    before = _positive(_pick(values, "entryremainingcapacity"))
    after = _positive(_pick(values, "exitremainingcapacity"))
    lost_mwh = before - after if before and after else _number(_pick(values, "discharge"))
    lost_percent = lost_mwh / full * 100 if lost_mwh is not None and full else None
    if lost_percent is None:
        lost_percent = _number(_pick(values, "energydrain.percent", "batterydrainpercent"))
    if lost_percent is not None and abs(lost_percent) > 110:
        lost_percent = lost_mwh = None

    woken_by = _pick(values, "exitreason", "wakereason", "exitsource", "wakesource").strip()
    network = records.get("networking in standby", "").strip().lower()
    return Session(
        kind=kind,
        start=start,
        seconds=seconds,
        software_deep=deep("sw", "software"),
        hardware_deep=deep("hw", "hardware"),
        plugged_in=_yes_no(_pick(values, "ac", "onac")),
        charge_start=min(before / full * 100, 100.0) if before and full else None,
        charge_end=min(after / full * 100, 100.0) if after and full else None,
        lost_percent=lost_percent,
        lost_mwh=lost_mwh,
        woken_by=clean_name(woken_by) if woken_by else "",
        network={"connected": True, "disconnected": False}.get(network),
        blockers=_blockers(element, seconds) if seconds else [],
    )


def _overlaps(session: Session, others: list[Session]) -> bool:
    """True if at least half of this session is already covered by the others (sorted by start)."""
    if not others:
        return False
    first = bisect_left(others, session.start - timedelta(seconds=LONGEST_SESSION), key=lambda s: s.start)
    covered = 0.0
    for other in others[first:]:
        if other.start >= session.end:
            break
        covered += max((min(session.end, other.end) - max(session.start, other.start)).total_seconds(), 0)
    return covered >= session.seconds / 2


def _battery(root: ET.Element) -> Battery | None:
    """All batteries together: some laptops have two."""
    design = full = 0.0
    cycles = 0
    for element in root.iter():
        if _local_name(element.tag) == "battery":
            values = _fields(element)
            one_design = _positive(_pick(values, "designcapacity"))
            one_full = _positive(_pick(values, "fullchargecapacity"))
            if one_design or one_full:
                design += one_design or one_full
                full += one_full or one_design
                cycles = max(cycles, int(_positive(_pick(values, "cyclecount")) or 0))
    return Battery(design, full, cycles) if full else None


def _charges(root: ET.Element, full_mwh: float | None) -> list[Charge]:
    charges = []
    for element in root.iter():
        if _local_name(element.tag) != "drain":
            continue
        values = _fields(element)
        start = _datetime(_pick(values, "localstarttimestamp", "starttimestamp"))
        end = _datetime(_pick(values, "localendtimestamp", "endtimestamp"))
        full = _positive(_pick(values, "startfullchargecapacity", "fullchargecapacity")) or full_mwh
        first = _positive(_pick(values, "startchargecapacity"))
        last = _positive(_pick(values, "endchargecapacity"))
        if not (start and end and full and first and last):
            continue
        start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
        if end > start:
            charges.append(Charge(start, end, min(first / full * 100, 100.0),
                                  min(last / full * 100, 100.0),
                                  _yes_no(_pick(values, "ac")) is True))
    return sorted(charges, key=lambda charge: charge.start)


# --- reading the file -------------------------------------------------------


class _NoDoctype(ET.TreeBuilder):
    """Refuses a document type: a sleep report has none, and it can hide an entity bomb."""

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ReportError("This is not a sleep report.",
                          "The file declares its own document type, which a sleep report never does.")


def _parse_xml(data: bytes) -> ET.Element:
    def parse(source: bytes | str) -> ET.Element:
        return ET.fromstring(source, ET.XMLParser(target=_NoDoctype()))

    try:
        return parse(data)
    except (ET.ParseError, ValueError, LookupError):
        pass
    # Second try, for small flaws: a wrong encoding, or control characters in a device name.
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    text = data.decode(encoding, errors="replace")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]|&#(?:x0*1?[0-9a-fA-F]|0*(?:[12]?\d|3[01]));", " ", text)
    try:
        return parse(text)
    except (ET.ParseError, ValueError):
        raise ReportError(
            "This report is damaged or cut short.",
            "Windows may have been interrupted while it wrote the file. Reading a new report usually helps.",
        ) from None


def _check_size(size: int) -> None:
    if size > MAX_BYTES:
        raise ReportError("This file is too large to be a sleep report.",
                          "A sleep report is a few megabytes at most. Please check that you chose the right file.")


def parse_report(data: bytes) -> Report:
    """Turn the contents of a report file into a Report, or raise ReportError."""
    _check_size(len(data))
    if not data.strip(b"\x00 \r\n\t"):
        raise ReportError("This report is empty.", "Windows wrote nothing into the file. Please try again.")
    head = data[:4096].replace(b"\x00", b"").lower()
    if b"<html" in head or b"<!doctype html" in head:
        raise ReportError(
            "This is the web page version of the report.",
            "SleepWatch needs the XML version. Make one with: powercfg /sleepstudy /xml /output report.xml")

    root = _parse_xml(data)
    elements = [(_local_name(element.tag), element) for element in root.iter()]
    tags = {tag for tag, _ in elements}
    if _local_name(root.tag) != "sleepstudy" and not tags & (_WINDOWS_TAGS | {"sleepsession"}):
        raise ReportError("This file is not a sleep report.",
                          "SleepWatch reads files made with: powercfg /sleepstudy /xml")

    system: dict[str, str] = {}
    for tag, element in elements:
        if tag in ("connectedstandby", "platformrole") and element.text:
            system.setdefault(tag, element.text.strip())

    report = Report(
        battery=_battery(root),
        modern_standby=_yes_no(system.get("connectedstandby", "")),
        desktop=system.get("platformrole", "").lower() in ("desktop", "workstation", "1", "3"),
    )
    full = report.battery.full_mwh if report.battery else None
    report.charges = _charges(root, full)

    # The richer source first: a session that appears twice is only counted once.
    seen: set[tuple[str, datetime]] = set()
    for wanted in ({"recentusageinstance"}, _OTHER_TAGS, {"osstateinstance"}):
        known = sorted(report.sessions, key=lambda session: session.start)
        for tag, element in elements:
            if tag not in wanted or (tag in _OTHER_TAGS and len(element) == 0):
                continue
            entry = _read_entry(element, tag, full)
            if entry is None:
                report.unreadable += 1
                continue
            if (entry.kind, entry.start) in seen:
                continue
            if isinstance(entry, Session):
                if entry.seconds < SHORTEST_SESSION or _overlaps(entry, known):
                    continue
                report.sessions.append(entry)
            seen.add((entry.kind, entry.start))
            if entry.kind != OTHER and entry.seconds >= SHORTEST_SESSION:
                report.events.append(Event(entry.kind, entry.start, entry.seconds))
    report.sessions.sort(key=lambda session: session.start)
    report.events.sort(key=lambda event: event.start)
    return report


def read_report(path: Path) -> Report:
    try:
        _check_size(path.stat().st_size)
        data = path.read_bytes()
    except OSError as error:
        raise ReportError("This file could not be opened.",
                          error.strerror or "Please check that it still exists.") from None
    return parse_report(data)
