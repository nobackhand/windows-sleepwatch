"""From raw sessions to plain answers: did the laptop sleep well, and if not, why?

Everything here is plain calculation and wording, without any window or file.
The limits below are rules of thumb of SleepWatch, not official limits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median

from .report import HIBERNATE, SCREEN_OFF, SLEEP, Report, Session

GOOD, FAIR, BAD, UNKNOWN = "good", "fair", "bad", "unknown"

GOOD_LOSS, FAIR_LOSS = 0.8, 1.5  # percent of the battery per hour
GOOD_DEEP, FAIR_DEEP = 80, 50  # percent of the time in deep sleep
LONG_REST = 2 * 3600  # shorter ones do not count as a night
SHORT_REST = 10 * 60  # shorter ones are ignored
SHORT_WAKE = 10 * 60  # a shorter interruption does not end the night
BUSY = 10  # percent of the time: from here on a part is named as the cause

LEVEL_WORDS = {GOOD: "Slept well", FAIR: "Light sleep", BAD: "Slept badly", UNKNOWN: "Not known"}
LEVEL_SIGNS = {GOOD: "✓", FAIR: "~", BAD: "!", UNKNOWN: "?"}


@dataclass(frozen=True)
class Cause:
    """A busy part in plain words, with something to try."""

    name: str
    advice: str


_CAUSES = [
    # Pattern for the name and kind that Windows gives, plain name, advice.
    (r"bluetooth", "Bluetooth",
     "Try a night with Bluetooth switched off. If that helps, look for a newer Bluetooth driver from the laptop maker."),
    (r"wi-?fi|wlan|wireless|802\.11", "Wi-Fi",
     "Try a night in airplane mode. If that helps, look for a newer Wi-Fi driver from the laptop maker."),
    (r"ethernet|network|\blan\b|modem|wwan|mobile broadband", "the network",
     "Try a night in airplane mode or without the network cable. If that helps, look for a newer network driver."),
    (r"update|orchestrator", "Windows Update",
     "Updates often finish by themselves. Install what is waiting, restart once, and see how the next night goes."),
    (r"audio|sound|speaker|microphone", "sound",
     "Close apps that play or record sound before you shut the lid. A newer audio driver can help too."),
    (r"usb|xhci|\bhub\b", "a USB device",
     "Try a night with everything unplugged, then add the devices again one by one."),
    (r"nohwdrips|internalblocker|firmware|\bsoc\b|\bpep\b|acpi", "the laptop's own hardware",
     "This is usually up to the laptop maker. Look for a newer BIOS and chipset driver on their support page."),
    (r"nvme|storage|disk|sata|\bssd\b", "the drive",
     "Look for newer storage drivers and drive firmware from the laptop maker."),
    (r"graphics|display|gpu|video", "the graphics",
     "Look for a newer graphics driver from the laptop maker."),
    (r"timer|scheduler|scheduled|maintenance", "a scheduled task",
     "Look for programs that run at night, such as a backup, and see if they can run in the daytime."),
]


def explain_cause(name: str, kind: str = "") -> Cause:
    # The name says more than the kind, so it is tried first.
    for text in (name, kind):
        for pattern, plain, advice in _CAUSES:
            if re.search(pattern, text, re.IGNORECASE):
                return Cause(plain, advice)
    return Cause(name, "Search for this name together with your laptop's model. A newer driver or app version may help.")


@dataclass
class Night:
    """Sessions that belong together, with at most short interruptions between them."""

    sessions: list[Session]

    @property
    def start(self) -> datetime:
        return self.sessions[0].start

    @property
    def end(self) -> datetime:
        return max(session.end for session in self.sessions)

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()

    @property
    def is_long(self) -> bool:
        return self.seconds >= LONG_REST

    @property
    def interruptions(self) -> int:
        """How often it was in use for a moment, between two sessions."""
        return sum(1 for a, b in zip(self.sessions, self.sessions[1:]) if (b.start - a.end).total_seconds() >= 60)

    @property
    def never_slept(self) -> bool:
        return all(session.kind == SCREEN_OFF for session in self.sessions)

    @property
    def hibernated(self) -> bool:
        return any(session.kind == HIBERNATE for session in self.sessions)

    @property
    def plugged_in(self) -> bool:
        """Plugged in for at least a part of the time, so the battery says little."""
        lost = self.lost_percent
        return any(session.plugged_in for session in self.sessions) or (lost is not None and lost < -1)

    @property
    def charge_start(self) -> float | None:
        return self.sessions[0].charge_start

    @property
    def charge_end(self) -> float | None:
        return self.sessions[-1].charge_end

    @property
    def lost_percent(self) -> float | None:
        if self.charge_start is not None and self.charge_end is not None:
            return self.charge_start - self.charge_end
        known = [session.lost_percent for session in self.sessions if session.lost_percent is not None]
        return sum(known) if known else None

    @property
    def loss_per_hour(self) -> float | None:
        if self.plugged_in or self.lost_percent is None or self.seconds < SHORT_REST:
            return None
        return max(self.lost_percent, 0.0) / (self.seconds / 3600)

    @property
    def milliwatts(self) -> float | None:
        """Average power drawn, from the energy lost."""
        known = [s for s in self.sessions if s.lost_mwh is not None and s.lost_mwh > 0]
        if self.plugged_in or not known:
            return None
        return sum(s.lost_mwh for s in known) / sum(s.seconds for s in known) * 3600

    def _average(self, name: str) -> float | None:
        known = [(getattr(s, name), s.seconds) for s in self.sessions
                 if s.kind == SLEEP and getattr(s, name) is not None]
        total = sum(seconds for _, seconds in known)
        return sum(value * seconds for value, seconds in known) / total if total else None

    @property
    def software_deep(self) -> float | None:
        return self._average("software_deep")

    @property
    def hardware_deep(self) -> float | None:
        return self._average("hardware_deep")

    @property
    def deep(self) -> float | None:
        """Time in deep sleep. The hardware has the last word, if it says anything."""
        return self.hardware_deep if self.hardware_deep is not None else self.software_deep

    @property
    def blockers(self) -> list[tuple[str, str, float]]:
        """(name, kind, percent of the whole night), the busiest first."""
        busy: dict[tuple[str, str], float] = {}
        for session in self.sessions:
            for blocker in session.blockers:
                key = (blocker.name, blocker.kind)
                busy[key] = busy.get(key, 0) + blocker.percent * session.seconds
        found = [(name, kind, amount / self.seconds) for (name, kind), amount in busy.items()]
        return sorted(found, key=lambda item: -item[2])

    @property
    def cause(self) -> Cause | None:
        """What kept it awake. Only named when the night was not good and the part was really busy."""
        if self.level not in (FAIR, BAD) or not self.blockers:
            return None
        name, kind, percent = self.blockers[0]
        return explain_cause(name, kind) if percent >= BUSY else None

    @property
    def level(self) -> str:
        if self.never_slept:
            return BAD if self.is_long else UNKNOWN
        if self.loss_per_hour is not None:
            if self.loss_per_hour <= GOOD_LOSS or self.lost_percent <= 1:
                return GOOD
            return FAIR if self.loss_per_hour <= FAIR_LOSS else BAD
        if self.deep is not None:
            return GOOD if self.deep >= GOOD_DEEP else FAIR if self.deep >= FAIR_DEEP else BAD
        return UNKNOWN


def group_nights(sessions: list[Session]) -> list[Night]:
    """Oldest first."""
    nights: list[Night] = []
    for session in sorted(sessions, key=lambda s: s.start):
        if nights and (session.start - nights[-1].end).total_seconds() <= SHORT_WAKE:
            nights[-1].sessions.append(session)
        else:
            nights.append(Night([session]))
    return [night for night in nights if night.seconds >= SHORT_REST]


def last_days(nights: list[Night], days: int) -> list[Night]:
    """The nights of the last days, counted back from the newest one."""
    if not nights:
        return []
    limit = nights[-1].end - timedelta(days=days)
    return [night for night in nights if night.end > limit]


def latest(nights: list[Night]) -> Night | None:
    """The newest real night, or else the newest short rest."""
    long = [night for night in nights if night.is_long]
    return (long or nights or [None])[-1]


# --- wording ----------------------------------------------------------------


def duration(seconds: float) -> str:
    """`7 h 30 min`"""
    hours, minutes = divmod(round(seconds / 60), 60)
    if not hours:
        return f"{minutes} min"
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def spoken_duration(seconds: float) -> str:
    """`9 hours`: rounded the way people say it."""
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} minutes"
    halves = round(seconds / 1800)
    if halves == 2:
        return "1 hour"
    return f"{halves // 2}{'½' if halves % 2 else ''} hours"


def percent(value: float) -> str:
    return "less than 1%" if 0 < value < 0.5 else f"{max(round(value), 0)}%"


_MONTHS = ("January February March April May June July August September October November December").split()


def day_name(day: date) -> str:
    return f"{('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[day.weekday()]} {day.day} {_MONTHS[day.month - 1]}"


def night_title(night: Night, today: date | None = None) -> str:
    """`Last night`, `Mon 8 to Tue 9 March` or `Tue 9 March, daytime`"""
    first, last = night.start.date(), night.end.date()
    if first == last and night.start.hour >= 5:
        return f"{day_name(last)}, {'daytime' if night.end.hour < 21 else 'evening'}"
    if first == last:  # it went to bed after midnight
        first = last - timedelta(days=1)
    if last == today and (last - first).days == 1 and night.is_long:
        return "Last night"
    begin = day_name(first)
    return f"{begin.rpartition(' ')[0] if first.month == last.month else begin} to {day_name(last)}"


def times(night: Night) -> str:
    return f"{night.start:%H:%M} to {night.end:%H:%M}"


def _loss_words(night: Night) -> str:
    """`lost 3% in 9 hours`"""
    long = spoken_duration(night.seconds)
    if night.plugged_in:
        return f"plugged in for {long}"
    if night.lost_percent is None:
        return f"{long}, battery use not recorded"
    if night.lost_percent <= 0:
        return f"lost no battery in {long}"
    return f"lost {percent(night.lost_percent)} in {long}"


def headline(night: Night) -> str:
    """The answer, in one sentence."""
    loss = _loss_words(night)
    level, cause = night.level, night.cause
    if night.never_slept:
        return f"The screen was off, but it did not go to sleep: {loss}."
    if level == GOOD:
        return f"It slept well: {loss}."
    if level == UNKNOWN:
        return f"It slept, but Windows did not record how well: {loss}."
    if level == FAIR:
        return f"It slept lightly because of {cause.name}: {loss}." if cause else f"It slept, but not deeply: {loss}."
    if cause:
        verb = "It was" if night.plugged_in else "It"
        return f"Something kept it awake: {cause.name}. {verb} {loss}."
    if night.deep is not None and night.deep >= GOOD_DEEP:
        return f"It slept, but still used a lot of battery: {loss}."
    return f"Something kept it awake: {loss}."


def notes(night: Night) -> list[str]:
    """Short extra facts, the most important first."""
    found = []
    end = night.charge_end
    if end is not None and end <= 7 and not night.plugged_in:
        found.append(f"Only {percent(end)} of the battery was left at the end.")
    if night.level in (FAIR, BAD) and night.cause is None and not night.never_slept:
        found.append("Windows did not note which part was responsible.")
    if night.hibernated:
        found.append("After a while Windows hibernated it: everything is saved to the drive and the laptop is "
                     "practically off. Waking up then takes longer.")
    if night.level == GOOD and night.deep is not None and night.deep < FAIR_DEEP:
        found.append("It rarely reached the deepest sleep, but used little battery all the same.")
    if night.interruptions:
        found.append("It was awake for a moment " + (
            "once." if night.interruptions == 1 else f"{night.interruptions} times."))
    if any(session.network for session in night.sessions) and night.level != GOOD:
        found.append("It stayed connected to the network while it slept.")
    return found


def advice(night: Night) -> str:
    if night.level not in (FAIR, BAD):
        return ""
    if night.cause:
        return night.cause.advice
    if night.never_slept:
        return ("An app can stop a laptop from sleeping, for example while it plays sound or shows a video call. "
                "Close such apps, or put the laptop to sleep from the Start menu.")
    return ("Try a night with USB devices unplugged and in airplane mode. If that helps, bring things back one at a "
            "time. If not, look for a newer BIOS and newer drivers from the laptop maker.")


def summary(nights: list[Night]) -> str:
    """One or two sentences about several nights."""
    long = [night for night in nights if night.is_long]
    judged = [night for night in long if night.level != UNKNOWN]
    if not long:
        return "There was no rest of two hours or more in this period."
    if not judged:
        return "Windows did not record how well it slept in this period."
    good = sum(1 for night in judged if night.level == GOOD)
    count = len(judged)
    if count == 1:
        text = "One night so far. More nights give a better picture."
    elif good == count:
        text = f"All {count} nights were good."
    elif good == 0:
        text = f"None of the {count} nights was good."
    else:
        text = f"{good} of {count} nights {'was' if good == 1 else 'were'} good."
    losses = [max(night.lost_percent, 0) for night in judged if night.loss_per_hour is not None]
    if len(losses) > 1:
        text += f" A usual night on battery costs {percent(median(losses))}."
    causes: dict[str, int] = {}
    for night in judged:
        if night.cause:
            causes[night.cause.name] = causes.get(night.cause.name, 0) + 1
    if causes:
        name, often = max(causes.items(), key=lambda item: item[1])
        if often > 1:
            text += f" {name[0].upper()}{name[1:]} disturbed it {often} times."
    return text


def average_deep(nights: list[Night]) -> tuple[float | None, float | None]:
    """Average (software, hardware) deep sleep, where a longer night counts more."""
    def average(name: str) -> float | None:
        known = [(getattr(n, name), n.seconds) for n in nights if getattr(n, name) is not None]
        total = sum(seconds for _, seconds in known)
        return sum(value * seconds for value, seconds in known) / total if total else None

    return average("software_deep"), average("hardware_deep")


def report_notice(report: Report) -> tuple[str, str] | None:
    """What the user should know about this kind of computer, as (title, text)."""
    if report.battery is None and (report.desktop or not report.sessions):
        return ("This computer has no battery.",
                "It looks like a desktop PC, so sleep cannot drain anything. SleepWatch is made for laptops. "
                "You can still see when it slept, if Windows recorded that.")
    if report.modern_standby is False:
        return ("This laptop uses the older kind of sleep (S3).",
                "In S3 almost everything is switched off, so nothing can keep it busy and Windows records no deep "
                "sleep times. SleepWatch can show how much battery a night costs, if Windows recorded it, but not "
                "the reasons.")
    if not report.sessions:
        return ("Windows has not recorded any sleep yet.",
                "Close the lid for a night, or for a few hours, and read the report again afterwards. If the laptop "
                "is always shut down or plugged in with the lid open, there is nothing to measure.")
    return None


def battery_sentence(report: Report) -> str:
    battery = report.battery
    if not battery:
        return ""
    share = battery.full_mwh / battery.design_mwh * 100
    text = (f"A full battery now holds {battery.full_mwh / 1000:.1f} Wh. When new it was meant to hold "
            f"{battery.design_mwh / 1000:.1f} Wh, so {percent(min(share, 100))} is left.")
    if battery.cycles:
        text += f" It has been charged {battery.cycles} times (full cycles)."
    return text


def as_text(report: Report, nights: list[Night], today: date | None = None) -> str:
    """The result as plain text, to paste into a message. The computer's name and battery serial numbers are not in it."""
    lines = ["Sleep of this laptop, from SleepWatch", ""]
    newest = latest(nights)
    if newest:
        lines += [f"{night_title(newest, today)}: {headline(newest)}", summary(nights), ""]
    notice = report_notice(report)
    if notice:
        lines += [" ".join(notice), ""]
    for night in reversed([n for n in nights if n.is_long]):
        parts = [night_title(night), times(night), LEVEL_WORDS[night.level], _loss_words(night)]
        if night.deep is not None:
            parts.append(f"{percent(night.deep)} deep sleep")
        parts += [f"{name} busy {percent(share)}" for name, _, share in night.blockers[:3] if share >= 1]
        lines.append("- " + ", ".join(parts))
    if report.battery:
        lines += ["", battery_sentence(report)]
    return "\n".join(lines).strip() + "\n"
