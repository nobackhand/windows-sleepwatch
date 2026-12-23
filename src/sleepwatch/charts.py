"""Four small charts, drawn on a plain Tk canvas."""

from __future__ import annotations

import tkinter
from collections.abc import Callable
from datetime import datetime, time, timedelta

import customtkinter as ctk

from .nights import FAIR_DEEP, GOOD_DEEP, Night, percent
from .report import ACTIVE, HIBERNATE, OFF, SCREEN_OFF, SLEEP, Report
from .style import ACCENT, CARD, LEVEL, LINE, MUTED, SOFT, TEXT, color, font_family, scaling

KIND_COLORS = {
    ACTIVE: ("#D99A2B", "#D9A441"),
    SCREEN_OFF: ("#9DB0EA", "#5B70B8"),
    SLEEP: ("#3454C5", "#A9BBFF"),
    HIBERNATE: ("#6D4FA3", "#C3A5F0"),
    OFF: ("#C4CAD5", "#444C5B"),
}
KIND_WORDS = {ACTIVE: "In use", SCREEN_OFF: "Screen off", SLEEP: "Asleep", HIBERNATE: "Hibernating", OFF: "Switched off"}
CHARGING = ("#1C7449", "#76D1A3")


class Pen:
    """Draws in units that do not depend on the screen scaling."""

    def __init__(self, canvas: tkinter.Canvas, scale: float) -> None:
        self.canvas, self.scale = canvas, scale
        self.width = canvas.winfo_width() / scale
        self.height = canvas.winfo_height() / scale

    def box(self, x1: float, y1: float, x2: float, y2: float, fill: tuple[str, str]) -> None:
        s = self.scale
        left, right = round(x1 * s), max(round(x2 * s), round(x1 * s) + 1)
        self.canvas.create_rectangle(left, round(y1 * s), right, round(y2 * s), fill=color(fill), width=0)

    def line(self, x1: float, y1: float, x2: float, y2: float, fill: tuple[str, str] = LINE, dash: bool = False) -> None:
        s = self.scale
        self.canvas.create_line(x1 * s, y1 * s, x2 * s, y2 * s, fill=color(fill), width=max(round(s), 1),
                                dash=(round(3 * s), round(3 * s)) if dash else ())

    def text(self, x: float, y: float, text: str, anchor: str = "center", fill: tuple[str, str] = MUTED,
             size: int = 12, bold: bool = False) -> None:
        self.canvas.create_text(x * self.scale, y * self.scale, text=text, anchor=anchor, fill=color(fill),
                                font=(font_family(), -round(size * self.scale), "bold" if bold else "normal"))


class Chart(tkinter.Canvas):
    """Redraws itself when its size, the look or the scaling changes."""

    def __init__(self, parent: tkinter.Misc, height: int, draw: Callable[[Pen], None]) -> None:
        super().__init__(parent, highlightthickness=0, borderwidth=0, height=round(height * scaling(parent)))
        self._height, self._draw_on = height, draw
        self.bind("<Configure>", lambda _event: self.redraw())
        ctk.AppearanceModeTracker.add(self._on_look, self)
        ctk.ScalingTracker.add_widget(self._on_scaling, self)

    def _on_look(self, _mode: str) -> None:
        self.redraw()

    def _on_scaling(self, widget_scaling: float, _window_scaling: float) -> None:
        self.configure(height=round(self._height * widget_scaling))
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        self.configure(background=color(CARD))
        if self.winfo_width() > 50:
            self._draw_on(Pen(self, scaling(self)))

    def destroy(self) -> None:
        ctk.AppearanceModeTracker.remove(self._on_look)
        ctk.ScalingTracker.remove_widget(self._on_scaling, self)
        super().destroy()


def _grid(pen: Pen, top: float, bottom: float, left: float, right: float, values: list[float], highest: float) -> None:
    for value in values:
        y = bottom - (bottom - top) * value / highest
        pen.line(left, y, right, y)
        pen.text(left - 8, y, f"{value:.0f}%", "e")


def _slots(pen: Pen, nights: list[Night], left: float, bottom: float) -> tuple[float, float, int]:
    """Where the nights go, with their dates: (width of one place, width of one bar, dates are shown every n)."""
    slot = (pen.width - left) / len(nights)
    every = max(1, -(-34 // int(max(slot, 1))))
    for index, night in enumerate(nights):
        if (len(nights) - 1 - index) % every == 0:
            pen.text(left + slot * (index + 0.5), bottom + 14, f"{night.end.day}", "center")
    return slot, min(slot * 0.62, 40), every


def draw_losses(nights: list[Night]) -> Callable[[Pen], None]:
    """Battery lost in each night. A night at the charger gets a small neutral mark."""
    def draw(pen: Pen) -> None:
        left, top, bottom = 38, 20, pen.height - 24
        highest = max([10.0] + [night.lost_percent for night in nights if night.loss_per_hour is not None])
        highest = -(-highest // 10) * 10
        _grid(pen, top, bottom, left, pen.width, [0, highest / 2, highest], highest)
        slot, bar, every = _slots(pen, nights, left, bottom)
        for index, night in enumerate(nights):
            middle = left + slot * (index + 0.5)
            if night.loss_per_hour is None:
                pen.box(middle - bar / 2, bottom - 4, middle + bar / 2, bottom, SOFT)
                pen.text(middle, bottom - 13, "–")
                continue
            lost = max(night.lost_percent, 0)
            y = min(bottom - (bottom - top) * lost / highest, bottom - 2)
            pen.box(middle - bar / 2, y, middle + bar / 2, bottom, LEVEL[night.level])
            if every == 1:
                pen.text(middle, y - 9, f"{lost:.0f}%", fill=TEXT)
    return draw


def draw_deep_sleep(nights: list[Night]) -> Callable[[Pen], None]:
    """Two bars per night: ready for deep sleep (software) and really in it (hardware)."""
    def draw(pen: Pen) -> None:
        left, top, bottom = 44, 10, pen.height - 24
        _grid(pen, top, bottom, left, pen.width, [0, FAIR_DEEP, GOOD_DEEP, 100], 100)
        slot, bar, _ = _slots(pen, nights, left, bottom)
        for index, night in enumerate(nights):
            x = left + slot * (index + 0.5) - bar / 2
            for value, fill in ((night.software_deep, KIND_COLORS[SCREEN_OFF]), (night.hardware_deep, ACCENT)):
                if value is not None:
                    pen.box(x, bottom - max((bottom - top) * value / 100, 2), x + bar / 2 - 1, bottom, fill)
                x += bar / 2
    return draw


def draw_battery(report: Report, since: datetime) -> Callable[[Pen], None]:
    """The battery level over time, as thin columns."""
    charges = [charge for charge in report.charges if charge.end > since]

    def draw(pen: Pen) -> None:
        left, top, bottom = 44, 10, pen.height - 24
        _grid(pen, top, bottom, left, pen.width, [0, 50, 100], 100)
        first, last = max(charges[0].start, since), max(charge.end for charge in charges)
        span = max((last - first).total_seconds(), 1)
        width = pen.width - left

        def place(moment: datetime) -> float:
            return left + width * (moment - first).total_seconds() / span

        step, index = 3.0, 0
        for column in range(int(width / step)):
            moment = first + timedelta(seconds=span * (column + 0.5) * step / width)
            while index + 1 < len(charges) and charges[index].end < moment:
                index += 1
            charge = charges[index]
            if not charge.start <= moment <= charge.end:
                continue
            part = (moment - charge.start) / (charge.end - charge.start)
            level = charge.start_percent + (charge.end_percent - charge.start_percent) * part
            x = left + column * step
            pen.box(x, bottom - (bottom - top) * level / 100, x + step - 1, bottom,
                    CHARGING if charge.plugged_in else ACCENT)

        day = datetime.combine(first.date() + timedelta(days=1), time())
        every = max(1, -(-34 // max(int(width / (span / 86400)), 1)))
        count = 0
        while day < last:
            if count % every == 0:
                pen.line(place(day), bottom, place(day), bottom + 5)
                pen.text(place(day), bottom + 14, f"{day.day}")
            day += timedelta(days=1)
            count += 1
    return draw


ROW = 24


def days_height(report: Report, since: datetime) -> int:
    return 26 + ROW * len(_days(report, since))


def _days(report: Report, since: datetime) -> list[datetime]:
    """Midnight of each day with something in it, the newest first."""
    events = [event for event in report.events if event.end > since]
    if not events:
        return []
    day = datetime.combine(max(event.end for event in events).date(), time())
    first = datetime.combine(max(min(event.start for event in events), since).date(), time())
    return [day - timedelta(days=n) for n in range((day - first).days + 1)]


def draw_days(report: Report, since: datetime) -> Callable[[Pen], None]:
    """One line per day, from midnight to midnight."""
    order = [OFF, ACTIVE, SCREEN_OFF, SLEEP, HIBERNATE]
    events = sorted((event for event in report.events if event.end > since and event.kind in order),
                    key=lambda event: order.index(event.kind))

    def draw(pen: Pen) -> None:
        left, right = 44, pen.width - 14
        days = _days(report, since)
        bottom = 22 + ROW * len(days)
        for hour in range(0, 25, 6):
            x = left + (right - left) * hour / 24
            pen.text(x, 8, f"{hour:02}")
        for row, day in enumerate(days):
            y = 22 + row * ROW
            pen.text(left - 10, y + ROW / 2 - 2, f"{('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[day.weekday()]} {day.day}"
                     if left > 60 else f"{day.day}", "e")
            pen.box(left, y, right, y + ROW - 6, SOFT)
            for event in events:
                start = max((event.start - day).total_seconds() / 86400, 0)
                end = min((event.end - day).total_seconds() / 86400, 1)
                if start < end:
                    pen.box(left + (right - left) * start, y, left + (right - left) * end, y + ROW - 6,
                            KIND_COLORS[event.kind])
        for hour in range(6, 24, 6):
            x = left + (right - left) * hour / 24
            pen.line(x, 18, x, bottom - 4, CARD)
    return draw


def describe_losses(nights: list[Night]) -> str:
    """The same as the chart, in words."""
    known = [night for night in nights if night.loss_per_hour is not None]
    if not known:
        return "No battery use to show: it was plugged in, or Windows did not record it."
    worst = max(known, key=lambda night: night.lost_percent)
    return (f"Battery used in each night, by day of the month. The most was {percent(worst.lost_percent)}. "
            "A dash means it was plugged in or not recorded.")
