"""A made-up report, so that anyone can look around without a laptop or a report."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from .report import ACTIVE, OFF, SCREEN_OFF, SLEEP, Battery, Blocker, Charge, Event, Report, Session

_WIFI = ("Contoso Wi-Fi 7 Adapter", "Network")
_AUDIO = ("Contoso Audio Service", "Audio")
_HUB = ("Generic USB Hub", "USB")

# Oldest first: bedtime, hours of sleep, battery before, battery lost (None: plugged in),
# deep sleep of software and hardware, woken by, and the busiest part with its share of the night.
_NIGHTS = [
    ("23:05", 7.8, 84, 3, 97, 95, "Power button", _HUB, 2),
    ("22:40", 8.6, 71, 4, 96, 93, "Lid opened", _HUB, 3),
    ("23:30", 7.2, 90, 3, 98, 96, "Lid opened", _WIFI, 2),
    ("00:15", 7.9, 66, 11, 81, 72, "Keyboard", _WIFI, 19),
    ("23:50", 9.1, 88, 4, 97, 94, "Power button", _HUB, 2),
    ("22:55", 8.2, 58, None, 95, 92, "Lid opened", _WIFI, 4),
    ("23:20", 7.5, 93, 3, 98, 96, "Lid opened", _HUB, 1),
    ("22:35", 8.9, 77, 27, 38, 21, "Power button", _AUDIO, 74),
    ("23:10", 7.6, 82, 3, 97, 95, "Lid opened", _HUB, 2),
    ("23:45", 8.1, 69, 4, 96, 94, "Keyboard", _WIFI, 3),
    ("00:05", 8.8, 91, 4, 97, 95, "Power button", _HUB, 2),
    ("22:50", 7.9, 74, 3, 98, 96, "Lid opened", _WIFI, 2),
    ("23:15", 8.3, 86, 3, 97, 95, "Lid opened", _HUB, 2),
    ("22:40", 9.0, 79, 31, 34, 17, "Lid opened", _WIFI, 81),
]


def example_report(today: date | None = None) -> Report:
    today = today or date.today()
    report = Report(battery=Battery(design_mwh=60000, full_mwh=55800, cycles=112), modern_standby=True)
    previous_end: datetime | None = None
    level = 80.0
    for index, night in enumerate(_NIGHTS):
        bedtime, hours, before, lost, software, hardware, woken_by, part, share = night
        morning = today - timedelta(days=len(_NIGHTS) - 1 - index)
        clock = time.fromisoformat(bedtime)
        start = datetime.combine(morning if clock.hour < 12 else morning - timedelta(days=1), clock)
        if previous_end:
            _add_day(report, previous_end, start, level, before, index)
        after = before - lost if lost is not None else 100

        # The screen goes off first; a few minutes later the laptop is asleep.
        report.sessions.append(Session(
            SCREEN_OFF, start, 300, plugged_in=lost is None, charge_start=before, charge_end=before, lost_percent=0,
            woken_by="Sleep"))
        report.sessions.append(Session(
            SLEEP, start + timedelta(minutes=5), hours * 3600, software_deep=software, hardware_deep=hardware,
            plugged_in=lost is None, charge_start=before, charge_end=after, lost_percent=before - after,
            lost_mwh=(before - after) * 558.0, woken_by=woken_by, network=share > 10,
            blockers=[Blocker(*part, share), Blocker("Contoso Card Reader", "Storage", 0.6)]))
        report.events += [Event(s.kind, s.start, s.seconds) for s in report.sessions[-2:]]
        end = report.sessions[-1].end
        report.charges.append(Charge(start, end, before, after, lost is None))
        previous_end, level = end, after
    return report


def _add_day(report: Report, start: datetime, end: datetime, level: float, target: float, index: int) -> None:
    """Fill the time between two nights: work, lunch break, work, and the charger in the evening."""
    noon = start.replace(hour=12, minute=20)
    after_lunch = noon + timedelta(minutes=45)
    evening = start.replace(hour=18, minute=10)
    lowest = max(level - 45, 12)
    report.sessions.append(Session(
        SLEEP, noon, 45 * 60, software_deep=94, hardware_deep=90, plugged_in=False, charge_start=level - 20,
        charge_end=level - 20.4, lost_percent=0.4, lost_mwh=220, woken_by="Lid opened"))
    report.events += [
        Event(ACTIVE, start, (noon - start).total_seconds()),
        Event(SLEEP, noon, 45 * 60),
        Event(ACTIVE, after_lunch, (evening - after_lunch).total_seconds()),
        Event(OFF if index % 5 == 2 else ACTIVE, evening, (end - evening).total_seconds()),
    ]
    report.charges += [
        Charge(start, noon, level, level - 20, False),
        Charge(noon, after_lunch, level - 20, level - 20.4, False),
        Charge(after_lunch, evening, level - 20.4, min(lowest, level - 21), False),
        Charge(evening, end, min(lowest, level - 21), target, True),
    ]
