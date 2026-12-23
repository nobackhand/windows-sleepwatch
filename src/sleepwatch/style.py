"""Colors, fonts and the few building blocks that every screen uses.

Each color is a pair: (light look, dark look). CustomTkinter follows Windows.
"""

from __future__ import annotations

import tkinter
from collections.abc import Callable
from tkinter import font as tkfont

import customtkinter as ctk

from .nights import BAD, FAIR, GOOD, UNKNOWN

PAGE = ("#F3F4F7", "#12151B")
CARD = ("#FFFFFF", "#1C2029")
SOFT = ("#E9ECF2", "#2A303C")  # quiet buttons and empty parts of bars
SOFT_HOVER = ("#DCE1EA", "#363D4B")
LINE = ("#D9DDE5", "#313845")
TEXT = ("#1A1E27", "#E9ECF1")
MUTED = ("#555E6D", "#A5AEBD")
ACCENT = ("#3454C5", "#A9BBFF")
ACCENT_HOVER = ("#2A45A6", "#C2CFFF")
ON_ACCENT = ("#FFFFFF", "#141A2E")

LEVEL = {
    GOOD: ("#1C7449", "#76D1A3"),
    FAIR: ("#8A5800", "#EBBE66"),
    BAD: ("#B2362B", "#F59A8C"),
    UNKNOWN: ("#5B6474", "#A5AEBD"),
}
LEVEL_SOFT = {
    GOOD: ("#E3F3EA", "#1D3529"),
    FAIR: ("#FAEFD9", "#392F1B"),
    BAD: ("#FBE7E4", "#3A2422"),
    UNKNOWN: ("#E9ECF2", "#2A303C"),
}

_FONTS = ("Segoe UI", "Inter", "Helvetica Neue", "DejaVu Sans")


def font_family() -> str:
    installed = set(tkfont.families())
    return next((name for name in _FONTS if name in installed), "TkDefaultFont")


def color(pair: tuple[str, str]) -> str:
    return pair[ctk.get_appearance_mode() == "Dark"]


def scaling(widget: tkinter.Misc) -> float:
    return ctk.ScalingTracker.get_widget_scaling(widget)


def text_font(size: int = 14, bold: bool = False) -> ctk.CTkFont:
    return ctk.CTkFont(family=font_family(), size=size, weight="bold" if bold else "normal")


class Text(ctk.CTkLabel):
    """A label that wraps to the width it is given."""

    def __init__(self, parent: tkinter.Misc, text: str, size: int = 14, bold: bool = False,
                 text_color: tuple[str, str] = TEXT, **options: object) -> None:
        super().__init__(parent, text=text, font=text_font(size, bold), text_color=text_color,
                         justify="left", anchor="w", height=0, **options)
        self._wrapped_at = 0
        tkinter.Misc.bind(self, "<Configure>", self._wrap, add=True)

    def _wrap(self, event: tkinter.Event) -> None:
        width = int(event.width / scaling(self)) - 4
        if abs(width - self._wrapped_at) > 2 and width > 40:
            self._wrapped_at = width
            self.configure(wraplength=width)


class Card(ctk.CTkFrame):
    def __init__(self, parent: tkinter.Misc, **options: object) -> None:
        super().__init__(parent, **{"corner_radius": 14, "fg_color": CARD, **options})


def make_focusable(widget: ctk.CTkBaseClass, action: Callable[[], object], ring: tuple[str, str] = TEXT) -> None:
    """Let the keyboard reach a widget: Tab moves to it, Enter or Space uses it, and a ring shows where you are."""
    tkinter.Frame.configure(widget, takefocus=1)
    at_rest = {"border_width": widget.cget("border_width"), "border_color": widget.cget("border_color")}

    def on_focus(_event: tkinter.Event) -> None:
        if getattr(widget.winfo_toplevel(), "keyboard_in_use", True):
            widget.configure(border_width=2, border_color=ring)

    def on_key(_event: tkinter.Event) -> str:
        action()
        return "break"

    tkinter.Misc.bind(widget, "<FocusIn>", on_focus, add=True)
    tkinter.Misc.bind(widget, "<FocusOut>", lambda _event: widget.configure(**at_rest), add=True)
    for key in ("<Return>", "<KP_Enter>", "<space>"):
        tkinter.Misc.bind(widget, key, on_key, add=True)


def give_focus(widget: ctk.CTkBaseClass) -> None:
    """CustomTkinter would hand the focus on to a part inside the widget, where the keys do nothing."""
    tkinter.Misc.focus_set(widget)


class Button(ctk.CTkButton):
    """`main=True` for the one important action on a screen."""

    def __init__(self, parent: tkinter.Misc, text: str, action: Callable[[], object], main: bool = False,
                 **options: object) -> None:
        look = {
            "fg_color": ACCENT if main else SOFT,
            "hover_color": ACCENT_HOVER if main else SOFT_HOVER,
            "text_color": ON_ACCENT if main else TEXT,
            "text_color_disabled": ON_ACCENT if main else MUTED,
            "font": text_font(14, bold=main),
            "corner_radius": 9, "height": 38, "width": 0, "border_width": 0, "border_spacing": 6,
        }
        super().__init__(parent, text=text, command=action, **{**look, **options})
        make_focusable(self, self.invoke)


class Choice(ctk.CTkFrame):
    """A row of buttons of which one is chosen."""

    def __init__(self, parent: tkinter.Misc, options: list[str], chosen: str, action: Callable[[str], object]) -> None:
        super().__init__(parent, fg_color=SOFT, corner_radius=10)
        self._action = action
        self.buttons: dict[str, Button] = {}
        for index, option in enumerate(options):
            button = Button(self, option, lambda option=option: self.choose(option), height=30, corner_radius=8,
                            font=text_font(13))
            button.grid(row=0, column=index, padx=3, pady=3)
            self.buttons[option] = button
        self.chosen = ""
        self._show(chosen)

    def choose(self, option: str) -> None:
        if option != self.chosen:
            self._show(option)
            self._action(option)

    def _show(self, option: str) -> None:
        self.chosen = option
        for name, button in self.buttons.items():
            now = name == option
            button.configure(fg_color=CARD if now else SOFT, hover_color=CARD if now else SOFT_HOVER,
                             text_color=TEXT if now else MUTED, font=text_font(13, bold=now))
