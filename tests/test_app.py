"""The real window, used like a person would. Needs a screen, or a virtual one such as Xvfb."""

import time
import tkinter
from datetime import date

import customtkinter as ctk
import pytest
import samples
from sleepwatch import app as app_module
from sleepwatch import nights, storage, style
from sleepwatch.report import ReportError
from sleepwatch.style import Button, Text
from sleepwatch.windows import PermissionRefused

try:
    tkinter.Tk().destroy()
except tkinter.TclError:
    pytest.skip("no screen", allow_module_level=True)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    window = app_module.App(today=date(2031, 3, 5))
    errors = []
    window.report_callback_exception = lambda *error: errors.append(error)
    window.update()
    yield window
    window.update()
    ctk.set_widget_scaling(1)
    ctk.set_window_scaling(1)
    window.destroy()
    assert not errors, errors


def everything(widget):
    for child in widget.winfo_children():
        yield child
        yield from everything(child)


def words(app):
    app.update()
    return " ".join(str(w.cget("text")) for w in everything(app.column) if isinstance(w, ctk.CTkLabel))


def button(app, text):
    app.update()
    return next(w for w in everything(app) if isinstance(w, Button) and w.cget("text") == text and w.winfo_ismapped())


def wait_until(app, condition):
    end = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < end, "took too long"
        app.update()
        time.sleep(0.01)
    app.update()


def test_first_start_and_example(app):
    app.show_start()
    assert "Is your laptop empty in the morning?" in words(app)
    assert "administrator permission" in words(app)
    button(app, "See the example").invoke()
    assert "Something kept it awake: Wi-Fi. It lost 31% in 9 hours." in words(app)
    assert "made-up data" in words(app)


def test_every_button_of_the_result(app, monkeypatch):
    app.show_example()
    for period, count in (("7 days", 7), ("28 days", 7), ("14 days", 7)):
        button(app, period).invoke()
        assert len(app.rows) == count
    button(app, "Show all 14").invoke()
    assert len(app.rows) == 14
    button(app, "Include short rests").invoke()
    assert len(app.rows) == 27
    for row in app.rows:
        row.toggle()
        app.update()
    assert "Busy while it should have been asleep" in words(app)
    assert "mW on average" in words(app)
    app.rows[0].toggle()
    assert app.rows[0].more is None
    button(app, "Battery level").invoke()
    assert "93% is left" in words(app)
    button(app, "Day by day").invoke()
    assert "Switched off" in words(app)
    button(app, "Deep sleep").invoke()
    assert "DRIPS (deepest runtime idle platform state)" in words(app)
    button(app, "Copy as text").invoke()
    assert "It lost 31% in 9 hours" in app.clipboard_get()
    button(app, "Copied")

    monkeypatch.setattr(app_module.filedialog, "askopenfilename", lambda **_: "")
    button(app, "Open a report file").invoke()
    assert app.source.startswith("Example")


def test_reading_a_new_report_and_starting_again(app, monkeypatch):
    answered = []

    def windows(path, window):
        while not answered:
            time.sleep(0.01)
        path.write_text(samples.STATES, encoding="utf-8")

    monkeypatch.setattr(storage, "make_report", windows)
    app.show_welcome()
    button(app, "Read my sleep report").invoke()
    assert "Waiting for Windows" in words(app)
    answered.append(True)
    wait_until(app, lambda: app.report)
    assert "It slept well: lost 4% in 8½ hours." in words(app)
    app.report = None
    app.show_start()
    assert "It slept well: lost 4% in 8½ hours." in words(app)
    assert "does not contain the computer's name" in words(app)


@pytest.mark.parametrize("error, expected", [
    (PermissionRefused(), "Nothing was read or changed."),
    (ReportError("A title.", "An advice."), "A title. An advice."),
    (RuntimeError("secret path"), "Something unexpected happened."),
])
def test_problems_are_explained(app, monkeypatch, error, expected):
    def fail(path, window):
        raise error

    monkeypatch.setattr(storage, "make_report", fail)
    app.read_new()
    wait_until(app, lambda: not app.waiting)
    assert expected in words(app)
    assert "secret path" not in words(app)
    button(app, "Try again").invoke()
    wait_until(app, lambda: not app.waiting)
    button(app, "Back to the start").invoke()
    assert "Is your laptop empty" in words(app)
    app.show_example()
    app.read_new()
    wait_until(app, lambda: not app.waiting)
    button(app, "Back to the last result").invoke()
    assert "Your nights" in words(app)


def test_the_window_stays_alive_and_waiting_can_be_stopped(app, monkeypatch):
    done = []

    def slow(path, window):
        while not done:
            time.sleep(0.01)
        path.write_text(samples.STATES, encoding="utf-8")

    monkeypatch.setattr(storage, "make_report", slow)
    app.show_welcome()
    app.read_new()
    begin = time.monotonic()
    app.update()
    assert time.monotonic() - begin < 1
    button(app, "Stop waiting").invoke()
    assert "Is your laptop empty" in words(app)
    app.read_new()
    assert "still busy" in words(app)
    done.append(True)
    wait_until(app, lambda: not app._reading)
    assert app.report is None, "an answer that came too late does not change the screen"
    app.read_new()
    wait_until(app, lambda: app.report)


@pytest.mark.parametrize("name", samples.ALL_GOOD_FILES)
def test_files_of_every_kind(app, tmp_path, name):
    path = tmp_path / "report.xml"
    path.write_text(samples.ALL_GOOD_FILES[name], encoding="utf-8")
    app.open_file(path)
    wait_until(app, lambda: app.report)
    shown = words(app)
    assert "MADE" not in shown
    newest = nights.latest(app.nights)
    if newest:
        assert nights.headline(newest) in shown
    notice = nights.report_notice(app.report)
    if notice:
        assert notice[1] in shown
    if name == "s3 empty":
        assert "The details" not in shown, "there is nothing to show"
        return
    for detail in ("Battery level", "Day by day", "Deep sleep"):
        button(app, detail).invoke()
        app.update()


def test_a_wrong_file(app, tmp_path):
    path = tmp_path / "page.html"
    path.write_text("<html></html>")
    app.open_file(path)
    wait_until(app, lambda: not app.waiting)
    assert "web page version" in words(app)


def test_keyboard(app):
    app.show_example()
    app.update()
    app.focus_force()
    app.event_generate("<Tab>")
    app.update()
    reached = []
    for _ in range(40):
        widget = app.focus_get()
        if widget in reached:
            break
        reached.append(widget)
        top = widget.winfo_rooty() - app.canvas.winfo_rooty()
        if str(widget).startswith(str(app.column)):
            assert -1 <= top and top + widget.winfo_height() <= app.canvas.winfo_height() + 1, "can be seen"
        assert widget.cget("border_width") == 2, "has a ring"
        widget.event_generate("<Tab>")
        app.update()
    names = {w.cget("text") for w in reached if isinstance(w, Button)}
    assert {"Read my sleep report", "7 days", "Show all 14", "Battery level", "Copy as text"} <= names
    assert set(app.rows) <= set(reached)

    row = app.rows[2]
    row.focus_force()
    row.event_generate("<Return>")
    assert row.more
    row.event_generate("<space>")
    assert not row.more
    style.give_focus(app.period.buttons["7 days"])
    app.update()
    app.period.buttons["7 days"].event_generate("<Return>")
    app.update()
    assert app.days == 7
    assert app.focus_get() is app.period.buttons["7 days"], "the focus is not lost"
    app.event_generate("<End>")
    app.update()
    assert app.canvas.yview()[1] == 1
    app.event_generate("<Home>")
    app.update()
    assert app.canvas.yview()[0] == 0
    app.event_generate("<Next>")
    app.update()
    assert app.canvas.yview()[0] > 0


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 2])
@pytest.mark.parametrize("look", ["light", "dark"])
def test_nothing_is_cut_off_in_a_small_window(app, scale, look):
    ctk.set_appearance_mode(look)
    ctk.set_widget_scaling(scale)
    ctk.set_window_scaling(scale)
    app.geometry("440x420")
    for show in (app.show_welcome, app.show_example, lambda: app.show_message("Title", "Text " * 40, app.read_new)):
        show()
        for _ in range(6):
            app.update()
            time.sleep(0.02)
        if show == app.show_example:
            app.rows[0].toggle()
            app.update()
        right = app.canvas.winfo_rootx() + app.canvas.winfo_width()
        for widget in everything(app.column):
            if isinstance(widget, (Text, Button)) and widget.winfo_ismapped():
                assert widget.winfo_rootx() + widget.winfo_width() <= right
                assert widget.winfo_reqwidth() <= widget.winfo_width() + 6 * scale, widget.cget("text")


def _luminance(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_contrast():
    pairs = [(style.TEXT, back) for back in (style.PAGE, style.CARD, style.SOFT, style.SOFT_HOVER)]
    pairs += [(style.MUTED, back) for back in (style.PAGE, style.CARD, style.SOFT)]
    pairs += [(style.ON_ACCENT, style.ACCENT), (style.ON_ACCENT, style.ACCENT_HOVER)]
    for level in style.LEVEL:
        pairs += [(style.LEVEL[level], style.LEVEL_SOFT[level]), (style.TEXT, style.LEVEL_SOFT[level]),
                  (style.CARD, style.LEVEL[level])]
    for front, back in pairs:
        for look in (0, 1):
            light, dark = sorted((_luminance(front[look]), _luminance(back[look])), reverse=True)
            assert (light + 0.05) / (dark + 0.05) >= 4.5, (front, back, look)
