"""The judgement and the sentences."""

from datetime import date, datetime, timedelta

import pytest
import samples
from sleepwatch import nights
from sleepwatch.example import example_report
from sleepwatch.nights import BAD, FAIR, GOOD, UNKNOWN, Night
from sleepwatch.report import HIBERNATE, SCREEN_OFF, SLEEP, Blocker, Session, parse_report

START = datetime(2031, 3, 4, 22, 0)
WIFI = Blocker("Fabrikam Wireless 500", "Network", 60)


def session(hours=8.0, lost=None, deep=None, kind=SLEEP, start=START, **more):
    return Session(kind, start, hours * 3600, lost_percent=lost, hardware_deep=deep, **more)


def night(*args, **more):
    return Night([session(*args, **more)])


@pytest.mark.parametrize("made, level, sentence", [
    (night(9, 3, 95), GOOD, "It slept well: lost 3% in 9 hours."),
    (night(8.5, 0.2, 95), GOOD, "It slept well: lost less than 1% in 8½ hours."),
    (night(8, 0, 95), GOOD, "It slept well: lost no battery in 8 hours."),
    (night(8, None, 95, plugged_in=True), GOOD, "It slept well: plugged in for 8 hours."),
    (night(8, -40, 95), GOOD, "It slept well: plugged in for 8 hours."),
    (night(8, None, 95), GOOD, "It slept well: 8 hours, battery use not recorded."),
    (night(8, 9, 60), FAIR, "It slept, but not deeply: lost 9% in 8 hours."),
    (night(8, 9, 60, blockers=[WIFI]), FAIR, "It slept lightly because of Wi-Fi: lost 9% in 8 hours."),
    (night(8, 31, 10, blockers=[WIFI]), BAD, "Something kept it awake: Wi-Fi. It lost 31% in 8 hours."),
    (night(8, None, 10, plugged_in=True, blockers=[WIFI]), BAD,
     "Something kept it awake: Wi-Fi. It was plugged in for 8 hours."),
    (night(8, 31, 10), BAD, "Something kept it awake: lost 31% in 8 hours."),
    (night(8, 31, 95), BAD, "It slept, but still used a lot of battery: lost 31% in 8 hours."),
    (night(5, 18, kind=SCREEN_OFF), BAD, "The screen was off, but it did not go to sleep: lost 18% in 5 hours."),
    (night(8), UNKNOWN, "It slept, but Windows did not record how well: 8 hours, battery use not recorded."),
])
def test_headlines(made, level, sentence):
    assert made.level == level
    assert nights.headline(made) == sentence


@pytest.mark.parametrize("lost, level", [(6.4, GOOD), (6.5, FAIR), (12, FAIR), (12.1, BAD)])
def test_limits_per_hour(lost, level):
    assert night(8, lost).level == level


def test_one_percent_in_a_short_rest_is_not_a_problem():
    assert night(0.5, 1, 90).level == GOOD


def test_a_small_blocker_is_not_blamed():
    assert night(8, 31, 10, blockers=[Blocker("Part", "", 4)]).cause is None
    assert night(8, 3, 95, blockers=[WIFI]).cause is None, "a good night needs no culprit"


def test_sessions_with_short_breaks_make_one_night():
    parts = [session(0.5, 0.5, kind=SCREEN_OFF), session(4, 2, 90, start=START + timedelta(hours=0.5)),
             session(3, 1, 96, start=START + timedelta(hours=4.6)), session(1, 1, 90, start=START + timedelta(hours=12))]
    first, second = nights.group_nights(list(reversed(parts)))
    assert len(first.sessions) == 3
    assert first.interruptions == 1
    assert first.lost_percent == 3.5
    assert first.hardware_deep == pytest.approx((4 * 90 + 3 * 96) / 7), "a longer sleep counts more"
    assert not second.is_long
    assert nights.latest([first, second]) is first


def test_battery_percentages_before_and_after_win():
    made = Night([session(4, None, charge_start=80, charge_end=70),
                  session(4, None, start=START + timedelta(hours=4), charge_start=70, charge_end=5)])
    assert made.lost_percent == 75
    assert "Only 5% of the battery was left at the end." in nights.notes(made)


def test_power_in_milliwatts():
    assert night(10, 5, lost_mwh=3000).milliwatts == pytest.approx(300)


def test_hibernation_is_explained():
    made = Night([session(3, 2, 90), session(5, 0, kind=HIBERNATE, start=START + timedelta(hours=3))])
    assert made.level == GOOD
    assert any("hibernated" in note for note in nights.notes(made))


def test_very_short_rests_are_ignored():
    assert nights.group_nights([session(0.1)]) == []
    assert nights.latest([]) is None


@pytest.mark.parametrize("name, kind, plain", [
    ("Fabrikam Wi-Fi 9", "Network", "Wi-Fi"), ("Fabrikam Bluetooth", "USB", "Bluetooth"),
    ("NoHwDrips.InternalBlocker", "Firmware", "the laptop's own hardware"), ("Update Orchestrator", "", "Windows Update"),
    ("Fabrikam X1", "Audio", "sound"), ("Some app", "", "Some app"),
])
def test_causes_in_plain_words(name, kind, plain):
    cause = nights.explain_cause(name, kind)
    assert cause.name == plain
    assert cause.advice


@pytest.mark.parametrize("seconds, exact, spoken", [
    (45 * 60, "45 min", "45 minutes"), (95 * 60, "1 h 35 min", "1½ hours"), (27000, "7 h 30 min", "7½ hours"),
    (28800, "8 h", "8 hours"), (3599.9, "1 h", "60 minutes"),
])
def test_durations(seconds, exact, spoken):
    assert nights.duration(seconds) == exact
    assert nights.spoken_duration(seconds) == spoken


def test_titles():
    made = night(8)
    assert nights.night_title(made) == "Tue 4 to Wed 5 March"
    assert nights.night_title(made, date(2031, 3, 5)) == "Last night"
    assert nights.night_title(night(5, start=datetime(2031, 3, 1, 0, 30))) == "Fri 28 February to Sat 1 March"
    assert nights.night_title(night(2, start=datetime(2031, 3, 4, 12, 0))) == "Tue 4 March, daytime"
    assert nights.night_title(night(3, start=datetime(2031, 3, 4, 19, 0))) == "Tue 4 March, evening"
    assert nights.night_title(night(60)) == "Tue 4 to Fri 7 March"


def test_summary():
    def several(*losses):
        return [night(8, lost, start=START + timedelta(days=n), blockers=[WIFI]) for n, lost in enumerate(losses)]

    assert nights.summary(several(3, 4, 30, 31)) == (
        "2 of 4 nights were good. A usual night on battery costs 17%. Wi-Fi disturbed it 2 times.")
    assert nights.summary(several(2, 2)) == "All 2 nights were good. A usual night on battery costs 2%."
    assert nights.summary(several(30, 30)).startswith("None of the 2 nights was good.")
    assert nights.summary(several(3)).startswith("One night so far.")
    assert "no rest" in nights.summary([])
    assert "did not record" in nights.summary([night(8)])


def test_period_counts_back_from_the_newest_night():
    many = [night(8, 3, start=START + timedelta(days=n)) for n in range(20)]
    assert nights.last_days(many, 7) == many[-7:]
    assert nights.last_days([], 7) == []


def test_notices_for_other_computers():
    def notice(text):
        found = nights.report_notice(parse_report(text.encode()))
        return found[0] if found else None

    assert notice(samples.DESKTOP) == "This computer has no battery."
    assert "S3" in notice(samples.S3) and "S3" in notice(samples.S3_EMPTY)
    assert "not recorded any sleep" in notice(samples.NO_SLEEP)
    assert notice(samples.STATES) is None


def test_average_deep_sleep_is_weighted():
    assert nights.average_deep([night(8, deep=90), night(2, deep=40)]) == (None, pytest.approx(80))


@pytest.mark.parametrize("name", samples.ALL_GOOD_FILES)
def test_text_to_share_contains_no_computer_name_or_serial_number(name):
    report = parse_report(samples.ALL_GOOD_FILES[name].encode())
    text = nights.as_text(report, nights.group_nights(report.sessions))
    assert text.strip()
    assert "MADE" not in text


def test_example():
    report = example_report(date(2031, 3, 5))
    made = nights.group_nights(report.sessions)
    long = [n for n in made if n.is_long]
    assert len(long) == 14
    assert {n.level for n in long} == {GOOD, FAIR, BAD}
    assert nights.night_title(long[-1], date(2031, 3, 5)) == "Last night"
    assert nights.headline(long[-1]) == "Something kept it awake: Wi-Fi. It lost 31% in 9 hours."
    for before, after in zip(report.events, report.events[1:]):
        assert after.start == before.end, "the days have no gaps"
    assert all(0 <= value <= 100 for c in report.charges for value in (c.start_percent, c.end_percent))
