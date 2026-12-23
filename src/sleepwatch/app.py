"""The window: start, waiting, result and message screens."""

from __future__ import annotations

import gc
import queue
import sys
import threading
import tkinter
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from . import charts, nights, storage
from .example import example_report
from .nights import LEVEL_SIGNS, LEVEL_WORDS, UNKNOWN, Night
from .report import ACTIVE, HIBERNATE, OFF, SCREEN_OFF, SLEEP, Report, ReportError, read_report
from .style import (
    ACCENT,
    CARD,
    LEVEL,
    LEVEL_SOFT,
    LINE,
    MUTED,
    PAGE,
    SOFT,
    TEXT,
    Button,
    Card,
    Choice,
    Text,
    give_focus,
    make_focusable,
    scaling,
    text_font,
)
from .windows import PermissionRefused

COLUMN = 820  # the widest the text gets
PERIODS = {"7 days": 7, "14 days": 14, "28 days": 28}
FIRST_ROWS = 7

WHY_PERMISSION = ("Windows will ask for administrator permission, because only administrators may read the sleep "
                  "report. It is used for one thing: Microsoft's own tool powercfg writes the report. SleepWatch "
                  "itself runs without special rights.")
PROMISE = "SleepWatch only reads. It changes no settings and sends nothing out."


class App(ctk.CTk):
    def __init__(self, today: date | None = None) -> None:
        super().__init__(fg_color=PAGE)
        self.title("SleepWatch")
        self.today = today or date.today()
        self.report: Report | None = None
        self.nights: list[Night] = []
        self.source = ""
        self.days = 14
        self.show_all = self.show_short = False
        self.keyboard_in_use = False
        self._answers: queue.Queue = queue.Queue()
        self._job = 0  # counts up, so that an answer nobody waits for any more is ignored
        self._reading = False  # Windows can only be asked once at a time

        zoom = ctk.ScalingTracker.get_window_scaling(self)
        width = min(940, int(self.winfo_screenwidth() / zoom) - 40)
        height = min(860, int(self.winfo_screenheight() / zoom) - 100)
        self.geometry(f"{width}x{height}")
        self.minsize(min(440, width), min(400, height))

        # Fonts and widgets that are no longer needed must be cleaned up on this thread, never on a
        # background one: there, Tk can block. So Python does not clean up by itself, _new_screen does.
        gc.disable()
        storage.blank_raw_file()
        self._build_frame()
        self._bind_keys()
        self._next_check = self.after(100, self._check_answers)

    def destroy(self) -> None:
        self.after_cancel(self._next_check)
        super().destroy()
        gc.enable()

    # --- the frame around every screen --------------------------------------

    def _build_frame(self) -> None:
        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(fill="x", padx=24, pady=(16, 10))
        ctk.CTkLabel(self.header, text="SleepWatch", font=text_font(18, bold=True), text_color=TEXT).pack(side="left")
        self.read_button = Button(self.header, "Read a new report", self.read_new, main=True)

        self.page = ctk.CTkScrollableFrame(self, fg_color=PAGE, corner_radius=0,
                                           scrollbar_button_color=LINE, scrollbar_button_hover_color=MUTED)
        self.page.pack(fill="both", expand=True)
        self.canvas = self.page._parent_canvas  # needed to scroll by keyboard
        self.column = ctk.CTkFrame(self.page, fg_color="transparent")
        self.column.pack(fill="x", padx=24, pady=(0, 24))
        self.canvas.bind("<Configure>", self._center_column, add=True)
        self.canvas.configure(yscrollcommand=self._move_scrollbar)

    def _move_scrollbar(self, first: str, last: str) -> None:
        """Hide the bar while there is nothing to scroll."""
        bar = self.page._scrollbar
        bar.set(float(first), float(last))
        everything = float(first) <= 0 and float(last) >= 1
        bar.configure(button_color=PAGE if everything else LINE, button_hover_color=PAGE if everything else MUTED)

    def _center_column(self, event: tkinter.Event) -> None:
        width = event.width / scaling(self.page)
        margin = max((width - COLUMN) / 2, 24 if width > 600 else 14)
        self.column.pack_configure(padx=(margin, max(margin - 8, 6)))
        self.header.pack_configure(padx=(margin, margin + 8))

    def _new_screen(self, header_button: bool = False) -> None:
        for child in self.column.winfo_children():
            child.destroy()
        gc.collect()
        if header_button:
            self.read_button.configure(text="Read my sleep report" if self.source.startswith("Example")
                                       else "Read a new report")
            self.read_button.pack(side="right")
        else:
            self.read_button.pack_forget()
        self.canvas.yview_moveto(0)

    def _bind_keys(self) -> None:
        self.bind("<Key>", lambda _event: setattr(self, "keyboard_in_use", True), add=True)
        self.bind_all("<ButtonPress>", lambda _event: setattr(self, "keyboard_in_use", False), add=True)
        self.bind("<F5>", lambda _event: self.read_new())
        self.bind("<Control-o>", lambda _event: self.choose_file())
        self.bind("<Escape>", lambda _event: self.stop_waiting())
        for key, amount, unit in (("<Down>", 60, "px"), ("<Up>", -60, "px"),
                                  ("<Next>", 0.9, "page"), ("<Prior>", -0.9, "page")):
            self.bind(key, lambda _event, a=amount, u=unit: self._scroll(a, u))
        self.bind("<Home>", lambda _event: self.canvas.yview_moveto(0))
        self.bind("<End>", lambda _event: self.canvas.yview_moveto(1))
        self.bind("<FocusIn>", self._show_focused, add=True)

    def _scroll(self, amount: float, unit: str) -> None:
        visible = self.canvas.winfo_height()
        pixels = amount * visible if unit == "page" else amount * scaling(self.page)
        self._scroll_to(self.canvas.canvasy(0) + pixels)

    def _scroll_to(self, top: float) -> None:
        total = max(self.page.winfo_height(), 1)
        if total > self.canvas.winfo_height():
            self.canvas.yview_moveto(max(top, 0) / total)

    def _show_focused(self, event: tkinter.Event) -> None:
        """Scroll so that the widget with the keyboard focus can be seen."""
        widget = event.widget
        if not self.keyboard_in_use or not str(widget).startswith(str(self.column)):
            return
        top = widget.winfo_rooty() - self.page.winfo_rooty()
        bottom = top + widget.winfo_height()
        seen, visible = self.canvas.canvasy(0), self.canvas.winfo_height()
        if top < seen + 10:
            self._scroll_to(top - 20)
        elif bottom > seen + visible - 10:
            self._scroll_to(min(bottom - visible + 20, top - 20))

    # --- start, waiting and messages ----------------------------------------

    def show_start(self) -> None:
        """The last result if there is one, or else the welcome screen."""
        saved = storage.saved_report()
        if saved:
            report, made = saved
            self.show_result(report, f"Report from {nights.day_name(made.date())}, {made:%H:%M}")
        else:
            self.show_welcome()

    def show_welcome(self) -> None:
        self._job += 1
        self._new_screen()
        card = Card(self.column)
        card.pack(fill="x", pady=(8, 0))
        Text(card, "Is your laptop empty in the morning?", 24, bold=True).pack(fill="x", padx=28, pady=(28, 8))
        Text(card, "Windows keeps a diary of every sleep: how long, how deep, and what was busy in the meantime. "
                   "SleepWatch reads it and tells you in plain words how well your laptop slept.",
             15).pack(fill="x", padx=28)
        Button(card, "Read my sleep report", self.read_new, main=True, height=44).pack(anchor="w", padx=28, pady=(20, 10))
        Text(card, WHY_PERMISSION, 13, text_color=MUTED).pack(fill="x", padx=28, pady=(0, 24))

        other = Card(self.column)
        other.pack(fill="x", pady=(14, 0))
        Text(other, "Just looking around?", 16, bold=True).pack(fill="x", padx=28, pady=(20, 4))
        Text(other, "The example shows two weeks of a made-up laptop. It needs no permission and no report.",
             14, text_color=MUTED).pack(fill="x", padx=28)
        self._buttons(other, ("See the example", self.show_example),
                      ("Open a report file", self.choose_file)).pack(fill="x", padx=28, pady=(12, 20))
        Text(self.column, PROMISE, 13, text_color=MUTED).pack(fill="x", padx=28, pady=(16, 0))

    def _buttons(self, parent: tkinter.Misc, *buttons: tuple[str, Callable[[], object]], main: bool = False) -> ctk.CTkFrame:
        """Buttons next to each other, or below each other in a narrow window."""
        row = ctk.CTkFrame(parent, fg_color="transparent")
        made = [Button(row, text, action, main=main and index == 0) for index, (text, action) in enumerate(buttons)]

        def arrange(width: float) -> None:
            needed = sum(button.winfo_reqwidth() + 8 * scaling(self.page) for button in made)
            for index, button in enumerate(made):
                place = {"row": 0, "column": index} if needed <= width else {"row": index, "column": 0}
                button.grid(**place, sticky="w", padx=(0, 8), pady=(0, 6))

        arrange(COLUMN * 9)
        tkinter.Misc.bind(row, "<Configure>", lambda event: arrange(event.width), add=True)
        return row

    def show_waiting(self, title: str, text: str) -> None:
        self._new_screen()
        card = Card(self.column)
        card.pack(fill="x", pady=(8, 0))
        Text(card, title, 22, bold=True).pack(fill="x", padx=28, pady=(28, 8))
        Text(card, text, 15).pack(fill="x", padx=28)
        bar = ctk.CTkProgressBar(card, mode="indeterminate", height=6, fg_color=SOFT, progress_color=ACCENT)
        bar.pack(fill="x", padx=28, pady=22)
        bar.start()
        Button(card, "Stop waiting", self.stop_waiting).pack(anchor="w", padx=28, pady=(0, 24))
        self.waiting = True

    def show_message(self, title: str, text: str, retry: Callable[[], None] | None = None) -> None:
        self._new_screen()
        card = Card(self.column)
        card.pack(fill="x", pady=(8, 0))
        Text(card, title, 22, bold=True).pack(fill="x", padx=28, pady=(28, 8))
        Text(card, text, 15).pack(fill="x", padx=28, pady=(0, 18))
        buttons = [("Try again", retry)] if retry else []
        if self.report:
            buttons.append(("Back to the last result", lambda: self.show_result(self.report, self.source)))
        buttons += [("Open a report file", self.choose_file), ("See the example", self.show_example)]
        if not self.report:
            buttons.append(("Back to the start", self.show_welcome))
        self._buttons(card, *buttons, main=True).pack(fill="x", padx=28, pady=(0, 20))

    # --- getting a report ----------------------------------------------------

    waiting = False

    def read_new(self) -> None:
        if self._reading:
            self.show_message("Windows is still busy with the last request.",
                              "It may be waiting for your answer. Its permission prompt can hide behind this window or in "
                              "the taskbar. Answer it, then try again.", self.read_new)
            return
        self._reading = True
        self.show_waiting("Waiting for Windows",
                          "Please answer Yes when Windows asks for permission. After that it usually takes less than a "
                          "minute. " + WHY_PERMISSION)
        window = int(self.wm_frame(), 16) if sys.platform == "win32" else 0
        self._in_background(lambda: storage.new_report(window), self.read_new, "Report from today", asks_windows=True)

    def choose_file(self) -> None:
        name = filedialog.askopenfilename(parent=self, title="Open a sleep report",
                                          filetypes=[("Sleep report (XML)", "*.xml"), ("All files", "*.*")])
        if name:
            self.open_file(Path(name))

    def open_file(self, path: Path) -> None:
        self.show_waiting("Reading the report", "This takes a moment.")
        self._in_background(lambda: read_report(path), self.choose_file, "Report from a file")

    def show_example(self) -> None:
        self._job += 1
        self.waiting = False
        self.show_result(example_report(self.today), "Example with made-up data")

    def _in_background(self, work: Callable[[], Report], retry: Callable[[], None], source: str,
                       asks_windows: bool = False) -> None:
        self._job += 1
        job = self._job

        def run() -> None:
            try:
                answer: object = work()
            except Exception as error:
                answer = error
            self._answers.put((job, answer, retry, source, asks_windows))

        threading.Thread(target=run, daemon=True).start()

    def _check_answers(self) -> None:
        """The window itself may only be touched from this thread, so answers wait in a queue."""
        try:
            while True:
                job, answer, retry, source, asks_windows = self._answers.get_nowait()
                if asks_windows:
                    self._reading = False
                if job == self._job:
                    self.waiting = False
                    self._take_answer(answer, retry, source)
        except queue.Empty:
            pass
        self._next_check = self.after(100, self._check_answers)

    def _take_answer(self, answer: object, retry: Callable[[], None], source: str) -> None:
        if isinstance(answer, Report):
            self.show_result(answer, source)
        elif isinstance(answer, PermissionRefused):
            self.show_message("No permission, no problem.",
                              "Nothing was read or changed. Without permission Windows keeps its sleep report to "
                              "itself. You can try again at any time, or look at the example first.", retry)
        elif isinstance(answer, ReportError):
            self.show_message(answer.title, answer.advice, retry)
        else:
            self.show_message("Something unexpected happened.",
                              f"SleepWatch could not finish ({type(answer).__name__}). Please try again. If it happens "
                              "again, please tell us on the project page. Do not attach your sleep report: it contains "
                              "your computer's name and serial numbers.", retry)

    def stop_waiting(self) -> None:
        if not self.waiting:
            return
        self.waiting = False
        self._job += 1
        if self.report:
            self.show_result(self.report, self.source)
        else:
            self.show_welcome()

    # --- the result -----------------------------------------------------------

    def show_result(self, report: Report, source: str) -> None:
        self.waiting = False
        self.report, self.source = report, source
        self.nights = nights.group_nights(report.sessions)
        self.show_all = self.show_short = False
        self._new_screen(header_button=True)

        Text(self.column, source, 13, text_color=MUTED).pack(fill="x", padx=4, pady=(0, 6))
        newest = nights.latest(self.nights)
        if newest:
            self._answer_card(newest)
        notice = nights.report_notice(report)
        if notice:
            self._notice_card(*notice)
        elif not newest:
            self._notice_card("Windows recorded only very short rests.",
                              "Let the laptop sleep for a few hours and read the report again afterwards.")
        if self.nights:
            self._nights_card = Card(self.column)
            self._nights_card.pack(fill="x", pady=(14, 0))
            self._fill_nights()
        self._details_card = None
        if self.nights or report.events or report.charges:
            self._details_card = Card(self.column)
            self._details_card.pack(fill="x", pady=(14, 0))
            self.detail = "Deep sleep" if self.nights else "Day by day"
            self._fill_details()
        self._end_of_page()

    def _notice_card(self, title: str, text: str) -> None:
        card = Card(self.column)
        card.pack(fill="x", pady=(14, 0))
        Text(card, title, 18, bold=True).pack(fill="x", padx=24, pady=(20, 6))
        Text(card, text, 14).pack(fill="x", padx=24, pady=(0, 20))

    def _answer_card(self, night: Night) -> None:
        card = Card(self.column, fg_color=LEVEL_SOFT[night.level])
        card.pack(fill="x")
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=24, pady=(22, 6))
        badge(top, night.level, LEVEL[night.level], CARD).pack(side="left")
        ctk.CTkLabel(top, text=LEVEL_WORDS[night.level], font=text_font(14, bold=True),
                     text_color=LEVEL[night.level]).pack(side="left", padx=(8, 0))
        self.answer = Text(card, nights.headline(night), 25, bold=True)
        self.answer.pack(fill="x", padx=24)
        when = f"{nights.night_title(night, self.today)}, {nights.times(night)}."
        Text(card, " ".join([when, *nights.notes(night)]), 14).pack(fill="x", padx=24, pady=(8, 0))
        tip = nights.advice(night)
        if tip:
            Text(card, "What you can try", 14, bold=True).pack(fill="x", padx=24, pady=(14, 2))
            Text(card, tip, 14).pack(fill="x", padx=24)
        ctk.CTkFrame(card, fg_color="transparent", width=1, height=20).pack()

    # nights

    def _shown(self) -> list[Night]:
        return nights.last_days(self.nights, self.days)

    def _set_period(self, period: str) -> None:
        self.days = PERIODS[period]
        self.show_all = False
        self._fill_nights()
        self._fill_details()

    def _fill_nights(self) -> None:
        card = self._nights_card
        focused = self._remember_focus(card)
        for child in card.winfo_children():
            child.destroy()
        shown = self._shown()
        long = [night for night in shown if night.is_long]

        Text(card, "Your nights", 18, bold=True).pack(fill="x", padx=24, pady=(20, 8))
        period = next(name for name, days in PERIODS.items() if days == self.days)
        self.period = Choice(card, list(PERIODS), period, self._set_period)
        self.period.pack(anchor="w", padx=24, pady=(0, 10))
        Text(card, nights.summary(shown), 15).pack(fill="x", padx=24)
        if long:
            charts.Chart(card, 170, charts.draw_losses(long)).pack(fill="x", padx=(20, 24), pady=(12, 4))
            Text(card, charts.describe_losses(long), 13, text_color=MUTED).pack(fill="x", padx=24, pady=(0, 6))

        rows = list(reversed(shown if self.show_short else long))
        visible = rows if self.show_all else rows[:FIRST_ROWS]
        self.rows = [NightRow(card, night, self.today) for night in visible]
        for row in self.rows:
            row.pack(fill="x", padx=12)
        buttons = []
        if len(rows) > len(visible):
            buttons.append((f"Show all {len(rows)}", lambda: self._show_more("show_all")))
        short = len(shown) - len(long)
        if short and not self.show_short:
            buttons.append(("Include short rests" if long else "Show short rests", lambda: self._show_more("show_short")))
        if buttons:
            self._buttons(card, *buttons).pack(fill="x", padx=24, pady=(10, 0))
        ctk.CTkFrame(card, fg_color="transparent", width=1, height=14).pack()
        if focused:
            give_focus(self.period.buttons[period])

    def _remember_focus(self, card: ctk.CTkFrame) -> bool:
        """True if the keyboard focus is inside something that is about to be rebuilt."""
        return str(self.focus_get() or "").startswith(str(card) + ".")

    def _show_more(self, what: str) -> None:
        setattr(self, what, True)
        self._fill_nights()

    # details

    def _set_detail(self, detail: str) -> None:
        self.detail = detail
        self._fill_details()

    def _fill_details(self) -> None:
        card = self._details_card
        focused = self._remember_focus(card)
        for child in card.winfo_children():
            child.destroy()
        long = [night for night in self._shown() if night.is_long]
        moments = [night.end for night in self.nights[-1:]] + [event.end for event in self.report.events[-1:]]
        since = (max(moments) if moments else self.report.charges[-1].end) - timedelta(days=self.days)

        Text(card, "The details", 18, bold=True).pack(fill="x", padx=24, pady=(20, 8))
        self.details = Choice(card, ["Deep sleep", "Battery level", "Day by day"], self.detail, self._set_detail)
        self.details.pack(anchor="w", padx=24, pady=(0, 10))
        {"Deep sleep": self._deep_sleep, "Battery level": self._battery_level, "Day by day": self._day_by_day}[
            self.detail](card, long, since)
        ctk.CTkFrame(card, fg_color="transparent", width=1, height=18).pack()
        if focused:
            give_focus(self.details.buttons[self.detail])

    def _explain(self, card: ctk.CTkFrame, text: str) -> None:
        Text(card, text, 14).pack(fill="x", padx=24, pady=(0, 6))

    def _deep_sleep(self, card: ctk.CTkFrame, long: list[Night], _since: datetime) -> None:
        self._explain(card, "A sleeping laptop should spend most of its time in the deepest sleep, where it uses almost "
                            "no power. Windows calls this state DRIPS (deepest runtime idle platform state).")
        known = [night for night in long if night.deep is not None]
        if not known:
            self._explain(card, "Windows recorded no deep sleep times in this period.")
            return
        software, hardware = nights.average_deep(known)
        parts = []
        if software is not None:
            parts.append(f"The software was ready for it {nights.percent(software)} of the time (SW DRIPS).")
        if hardware is not None:
            parts.append(f"The hardware really was in it {nights.percent(hardware)} of the time (HW DRIPS).")
        self._explain(card, " ".join(parts) + f" SleepWatch calls {nights.GOOD_DEEP}% or more good.")
        self._legend(card, ("Software ready", charts.KIND_COLORS[SCREEN_OFF]), ("Hardware in deep sleep", ACCENT))
        charts.Chart(card, 190, charts.draw_deep_sleep(known)).pack(fill="x", padx=(20, 24), pady=(4, 0))

    def _battery_level(self, card: ctk.CTkFrame, _long: list[Night], since: datetime) -> None:
        if any(charge.end > since for charge in self.report.charges):
            self._explain(card, "How full the battery was, by day of the month.")
            self._legend(card, ("On battery", ACCENT), ("Plugged in", charts.CHARGING))
            charts.Chart(card, 190, charts.draw_battery(self.report, since)).pack(fill="x", padx=(20, 24), pady=(4, 8))
        else:
            self._explain(card, "Windows recorded no battery levels in this period.")
        if self.report.battery:
            self._explain(card, nights.battery_sentence(self.report))

    def _day_by_day(self, card: ctk.CTkFrame, _long: list[Night], since: datetime) -> None:
        kinds = {event.kind for event in self.report.events if event.end > since}
        if not kinds:
            self._explain(card, "Windows recorded nothing in this period.")
            return
        self._explain(card, "One line per day, from midnight to midnight. The numbers on the left are days of the month.")
        self._legend(card, *((charts.KIND_WORDS[kind], charts.KIND_COLORS[kind])
                             for kind in (ACTIVE, SCREEN_OFF, SLEEP, HIBERNATE, OFF) if kind in kinds))
        charts.Chart(card, charts.days_height(self.report, since), charts.draw_days(self.report, since)).pack(
            fill="x", padx=(10, 24), pady=(4, 0))

    def _legend(self, card: ctk.CTkFrame, *entries: tuple[str, tuple[str, str]]) -> None:
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=(2, 4))
        for index, (words, fill) in enumerate(entries):
            entry = ctk.CTkFrame(row, fg_color="transparent")
            entry.grid(row=index // 3, column=index % 3, sticky="w", padx=(0, 16))
            ctk.CTkFrame(entry, width=12, height=12, corner_radius=3, fg_color=fill).pack(side="left", padx=(0, 6))
            ctk.CTkLabel(entry, text=words, font=text_font(12), text_color=MUTED, height=20).pack(side="left")

    # end of the page

    def _end_of_page(self) -> None:
        row = self._buttons(self.column, ("Copy as text", self.copy_text), ("Open a report file", self.choose_file),
                            ("See the example", self.show_example))
        row.pack(fill="x", pady=(18, 4))
        self.copy_button = row.winfo_children()[0]
        text = PROMISE
        if self.report.unreadable:
            text = f"{self.report.unreadable} damaged entries in this report were skipped. {text}"
        if self.source.startswith("Example"):
            text += " Nothing you see here is a real computer."
        elif self.source != "Report from a file":
            text += (f" The last result is kept on this computer only, in {storage.FOLDER_FOR_PEOPLE}. It does not "
                     "contain the computer's name or battery serial numbers.")
        Text(self.column, text, 13, text_color=MUTED).pack(fill="x", padx=4, pady=(4, 0))

    def copy_text(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(nights.as_text(self.report, self._shown(), self.today))
        button = self.copy_button
        button.configure(text="Copied")
        self.after(1800, lambda: button.winfo_exists() and button.configure(text="Copy as text"))


def badge(parent: tkinter.Misc, level: str, fill: tuple[str, str], ink: tuple[str, str]) -> ctk.CTkFrame:
    """A round sign, so that the result can be told without seeing colors."""
    circle = ctk.CTkFrame(parent, width=26, height=26, corner_radius=13, fg_color=fill)
    ctk.CTkLabel(circle, text=LEVEL_SIGNS[level], font=text_font(14, bold=True), text_color=ink,
                 width=14, height=16).place(relx=0.5, rely=0.5, anchor="center")
    return circle


class NightRow(ctk.CTkFrame):
    """One night. Click it, or press Enter, to see more."""

    def __init__(self, parent: tkinter.Misc, night: Night, today: date) -> None:
        super().__init__(parent, fg_color=CARD, corner_radius=10)
        self.night = night
        self.more: ctk.CTkFrame | None = None
        head = self.head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=10, pady=8)
        head.grid_columnconfigure(1, weight=1)

        sign = badge(head, night.level, LEVEL_SOFT[night.level], LEVEL[night.level])
        sign.grid(row=0, column=0, rowspan=2, padx=(2, 12))
        ctk.CTkLabel(head, text=nights.night_title(night, today), font=text_font(14, bold=True), text_color=TEXT,
                     anchor="w", height=20).grid(row=0, column=1, sticky="ew")
        reason = night.cause.name if night.cause else ""
        what = LEVEL_WORDS[night.level] if night.is_long else "Short rest"
        ctk.CTkLabel(head, text=f"{what}{': ' + reason if reason else ''}, {nights.duration(night.seconds)}",
                     font=text_font(13), text_color=MUTED, anchor="w", height=20).grid(row=1, column=1, sticky="ew")
        if night.plugged_in:
            lost, unit = "–", "plugged in"
        elif night.lost_percent is None:
            lost, unit = "–", "not recorded"
        else:
            lost, unit = nights.percent(night.lost_percent).replace("less than ", "< "), "battery used"
        ctk.CTkLabel(head, text=lost, font=text_font(15, bold=True), text_color=TEXT, anchor="e", height=20).grid(
            row=0, column=2, sticky="e", padx=(8, 8))
        ctk.CTkLabel(head, text=unit, font=text_font(12), text_color=MUTED, anchor="e", height=20).grid(
            row=1, column=2, sticky="e", padx=(8, 8))
        self.arrow = ctk.CTkLabel(head, text="▸", font=text_font(14), text_color=MUTED, width=16)
        self.arrow.grid(row=0, column=3, rowspan=2)

        for widget in (self, head, *head.winfo_children(), *sign.winfo_children()):
            widget.bind("<Button-1>", lambda _event: self.toggle())
            widget.bind("<Enter>", lambda _event: self.configure(fg_color=SOFT))
            widget.bind("<Leave>", lambda _event: self.configure(fg_color=SOFT if self.more else CARD))
        self.configure(cursor="hand2")
        make_focusable(self, self.toggle)

    def toggle(self) -> None:
        if self.more:
            self.more.destroy()
            self.more = None
            self.arrow.configure(text="▸")
            self.configure(fg_color=CARD)
            return
        self.arrow.configure(text="▾")
        self.configure(fg_color=SOFT)
        self.more = ctk.CTkFrame(self, fg_color="transparent")
        self.more.pack(fill="x", padx=(50, 18), pady=(0, 14))
        night = self.night
        Text(self.more, " ".join([nights.headline(night), *nights.notes(night)]), 14).pack(fill="x", pady=(0, 8))
        for name, value in self._facts():
            line = ctk.CTkFrame(self.more, fg_color="transparent")
            line.pack(fill="x", pady=1)
            line.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(line, text=name, font=text_font(13), text_color=MUTED, anchor="nw", width=120, height=0).grid(
                row=0, column=0, sticky="nw")
            Text(line, value, 13).grid(row=0, column=1, sticky="ew")
        busy = [item for item in night.blockers if item[2] >= 0.5][:5]
        if busy:
            Text(self.more, "Busy while it should have been asleep", 13, bold=True).pack(fill="x", pady=(10, 4))
            for name, kind, share in busy:
                extra = f" ({kind})" if kind != "Other" and kind.lower() not in name.lower() else ""
                Text(self.more, f"{name}{extra}: {nights.percent(share)} of the time", 13).pack(fill="x")
                bar = ctk.CTkProgressBar(self.more, height=6, fg_color=LINE, progress_color=LEVEL[
                    night.level if share >= nights.BUSY else UNKNOWN], border_width=0)
                bar.set(min(share / 100, 1))
                bar.pack(fill="x", pady=(3, 8))
        tip = nights.advice(night)
        if tip:
            Text(self.more, "What you can try: " + tip, 13).pack(fill="x", pady=(6, 0))

    def _facts(self) -> list[tuple[str, str]]:
        night = self.night
        facts = [("Time", f"{nights.times(night)}, {nights.duration(night.seconds)}")]
        if night.charge_start is not None and night.charge_end is not None:
            power = f", about {night.milliwatts:.0f} mW on average" if night.milliwatts else ""
            facts.append(("Battery", f"{nights.percent(night.charge_start)} at first, {nights.percent(night.charge_end)} "
                                     f"at the end{power}"))
        elif night.milliwatts:
            facts.append(("Power used", f"about {night.milliwatts:.0f} mW on average"))
        if night.hardware_deep is not None:
            facts.append(("Deep sleep", f"{nights.percent(night.hardware_deep)} of the time (hardware, HW DRIPS)"))
        if night.software_deep is not None:
            facts.append(("Ready for it", f"{nights.percent(night.software_deep)} of the time (software, SW DRIPS)"))
        woken_by = night.sessions[-1].woken_by
        if woken_by and woken_by.lower() != "unknown":
            facts.append(("Woken by", f"{woken_by} (as Windows calls it)"))
        return facts
