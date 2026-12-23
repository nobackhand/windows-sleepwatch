"""The reader of report files."""

import os
import time
from datetime import datetime

import pytest
import samples
from samples import HOUR, study
from sleepwatch.report import ACTIVE, HIBERNATE, OFF, SCREEN_OFF, SLEEP, ReportError, clean_name, parse_report, read_report


def parse(text: str):
    return parse_report(text.encode("utf-8"))


def one(attributes: str, inside: str = "", tag: str = "OsStateInstance"):
    """A report with a single eight-hour sleep, with extra attributes."""
    report = parse(study(f'<{tag} Type="Sleep" LocalTimestamp="2031-01-01T22:00:00" Duration="{8 * HOUR}" {attributes}>'
                         f"{inside}</{tag}>"))
    assert len(report.sessions) == 1
    return report.sessions[0]


def test_values_in_attributes():
    report = parse(samples.ATTRIBUTES)
    first, second = report.sessions
    assert first.start == datetime(2031, 5, 11, 21, 30)
    assert first.seconds == 8 * 3600
    assert (first.software_deep, first.hardware_deep) == (95, 91)
    assert first.lost_percent == pytest.approx(3)
    assert first.woken_by == "Lid"
    assert first.plugged_in is False
    assert [blocker.name for blocker in first.blockers] == ["Fabrikam Wireless 500", "USB device VID_0000&PID_0001"]
    assert second.lost_percent == pytest.approx(20)  # uses the capacity of the battery itself
    assert [event.kind for event in report.events] == [SLEEP, ACTIVE, SLEEP]
    assert report.modern_standby is True


def test_values_in_state_records():
    report = parse(samples.STATES)
    short, screen, sleep = report.sessions
    assert (screen.kind, sleep.kind) == (SCREEN_OFF, SLEEP)
    assert screen.software_deep is None, "a missing value is not zero"
    assert short.hardware_deep == 0, "a recorded zero is a zero"
    assert sleep.software_deep == pytest.approx(95)
    assert sleep.hardware_deep == pytest.approx(87.5)
    assert sleep.lost_mwh == 2520
    assert sleep.lost_percent == pytest.approx(3.5)
    assert (sleep.charge_start, sleep.charge_end) == (pytest.approx(69.5), pytest.approx(66))
    assert sleep.network is False
    assert [event.kind for event in report.events] == [OFF, SLEEP, SCREEN_OFF, SLEEP, ACTIVE]


def test_values_in_child_elements():
    report = parse(samples.CHILDREN)
    first, second = report.sessions
    assert first.lost_percent == 4
    assert first.hardware_deep == 94.5, "a decimal comma is understood"
    assert second.seconds == 8 * 3600, "taken from start and end"
    assert second.hardware_deep == 0
    assert second.lost_percent is None
    assert report.battery.design_mwh == 40000
    assert report.battery.cycles == 9


def test_no_sleep_recorded():
    report = parse(samples.NO_SLEEP)
    assert report.sessions == []
    assert [event.kind for event in report.events] == [OFF, ACTIVE]
    assert [(c.start_percent, c.end_percent, c.plugged_in) for c in report.charges] == [(50, 100, True), (100, 75, False)]


def test_desktop_and_older_sleep():
    desktop = parse(samples.DESKTOP)
    assert desktop.battery is None and desktop.desktop
    older = parse(samples.S3)
    assert older.modern_standby is False
    assert older.sessions[0].lost_percent == pytest.approx(1)
    assert older.sessions[0].hardware_deep is None


def test_translated_words():
    session = parse(samples.FOREIGN).sessions[0]
    assert session.kind == SLEEP
    assert session.software_deep == pytest.approx(90)
    assert session.woken_by == "Bouton d’alimentation – 電源"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_encodings(encoding):
    text = samples.FOREIGN.replace('encoding="utf-8"', f'encoding="{encoding.removesuffix("-sig")}"')
    assert parse_report(text.encode(encoding)).sessions == parse(samples.FOREIGN).sessions


def test_wrong_encoding_and_control_characters_are_survived():
    wrong = samples.FOREIGN.encode("cp1252", errors="replace")
    assert len(parse_report(wrong).sessions) == 1
    assert one('ExitReason="Lid&#x0;&#1;"').woken_by == "Lid"
    assert one('ExitReason="Lid\x02"').woken_by == "Lid"
    assert one(r'ExitReason="USB\VID_0000&amp;PID_0001\SECRET"').woken_by == "USB device VID_0000&PID_0001"
    assert one('ExitReason=" "').woken_by == ""


@pytest.mark.parametrize("data, words", [
    (b"", "empty"),
    (b"  \n\x00\x00", "empty"),
    (samples.STATES.encode()[:900], "damaged"),
    (os.urandom(3000), ""),
    (b"\xff\xfe\x00", ""),
    (b"plain text", "damaged"),
    (b"<!DOCTYPE html><html><body>Sleep Study</body></html>", "web page"),
    ("<html><body>é".encode("utf-16"), "web page"),
    (b"<other><thing/></other>", "not a sleep report"),
    (b'<!DOCTYPE x [<!ENTITY a "aaaa">]><SleepStudy>&a;</SleepStudy>', "not a sleep report"),
])
def test_other_files_get_a_clear_message(data, words):
    with pytest.raises(ReportError) as error:
        parse_report(data)
    assert words in error.value.title
    assert error.value.advice


def test_missing_folder_and_huge_file(tmp_path, monkeypatch):
    for path in (tmp_path / "nothing.xml", tmp_path):
        with pytest.raises(ReportError):
            read_report(path)
    monkeypatch.setattr("sleepwatch.report.MAX_BYTES", 100)
    big = tmp_path / "big.xml"
    big.write_bytes(b"x" * 101)
    with pytest.raises(ReportError, match="too large"):
        read_report(big)


def test_a_very_large_report_is_read_in_reasonable_time():
    busy = '<Activator Name="Part" ActivePercent="3" />' * 5
    entries = "".join(
        f'<{tag} Type="Sleep" LocalTimestamp="20{31 + i // 8760}-{1 + i % 12:02}-{1 + i % 28:02}T{i % 24:02}:00:00" '
        f'Duration="{HOUR // 2}" Ac="0"><Activators>{busy}'
        f"</Activators></{tag}>"
        for i in range(20000) for tag in ("RecentUsageInstance", "OsStateInstance"))
    data = study(entries).encode()
    assert len(data) > 10_000_000
    begin = time.perf_counter()
    assert parse_report(data).sessions
    assert time.perf_counter() - begin < 60


def test_damaged_entries_are_skipped_and_counted():
    report = parse(study(f"""
        <OsStateInstance Type="Sleep" LocalTimestamp="yesterday" Duration="{HOUR}" />
        <OsStateInstance Type="Sleep" Duration="{HOUR}" />
        <OsStateInstance Type="Sleep" LocalTimestamp="2031-01-01T22:00:00" />
        <OsStateInstance Type="Sleep" LocalTimestamp="2031-01-01T22:00:00" Duration="-5" />
        <OsStateInstance Type="Sleep" LocalTimestamp="2031-01-01T22:00:00" Duration="9e99" />
        <OsStateInstance Type="Sleep" LocalTimestamp="2031-01-01T22:00:00" Duration="nan" />
        <OsStateInstance />
        <OsStateInstance Type="Sleep" LocalTimestamp="2031-01-02T22:00:00.1234567" Duration="{HOUR}" />"""))
    assert len(report.sessions) == 1
    assert report.unreadable == 7


@pytest.mark.parametrize("attributes", [
    'EntryRemainingCapacity="50000" ExitRemainingCapacity="4294967295"',
    'Discharge="inf"', 'Discharge="unknown"', 'Discharge="99999999"', "",
])
def test_impossible_battery_values_mean_unknown(attributes):
    assert one(attributes).lost_percent is None


def test_impossible_deep_sleep_means_unknown():
    assert one('HwDripsPercent="250" SwDripsPercent="NaN"').hardware_deep is None
    assert one("", '<OSStateRecord Name="HW DRIPS Time" Value="99999999999999999" />').hardware_deep is None


def test_charging_is_a_negative_loss():
    session = one('Ac="1" EntryRemainingCapacity="36000" ExitRemainingCapacity="72000"')
    assert session.plugged_in is True
    assert session.lost_percent == -50


def test_busy_time_can_be_given_as_a_duration():
    session = one("", f'<TopOffenders><Offender Name="Part" ActiveTime="{2 * HOUR}" /></TopOffenders>')
    assert session.blockers[0].percent == 25


def test_the_same_night_in_two_places_counts_once():
    both = study(f"""
        <RecentUsageInstance Type="ConnectedStandby" LocalTimestamp="2031-01-01T22:00:00" Duration="{8 * HOUR}" />
        <OsStateInstance Type="Sleep" LocalTimestamp="2031-01-01T22:01:00" Duration="{8 * HOUR}" />
        <OsStateInstance Type="Sleep" LocalTimestamp="2031-01-02T22:00:00" Duration="{8 * HOUR}" />
        <OsStateInstance Type="Hibernate" LocalTimestamp="2031-01-03T06:00:00" Duration="{HOUR}" />""")
    report = parse(both)
    assert [session.start.day for session in report.sessions] == [1, 2, 3]
    assert report.sessions[-1].kind == HIBERNATE
    assert len(report.events) == 3


def test_two_batteries_are_added_up():
    report = parse(study("", battery=samples.BATTERY.replace("</Batteries>", "") + samples.BATTERY.replace("<Batteries>", "")))
    assert report.battery.full_mwh == 144000


def test_time_only_in_utc_is_converted():
    report = parse(study(f'<OsStateInstance Type="Sleep" EntryTimestamp="2031-01-01T22:00:00Z" Duration="{HOUR}" />'))
    expected = datetime.fromisoformat("2031-01-01T22:00:00+00:00").astimezone().replace(tzinfo=None)
    assert report.sessions[0].start == expected


def test_device_names_lose_their_serial_number():
    assert clean_name(r"USB\VID_0000&PID_0001\SECRET") == "USB device VID_0000&PID_0001"
    assert clean_name(r"\\?\USB#VID_0000&PID_0001#SECRET#{00000000}") == "USB device VID_0000&PID_0001"
    assert clean_name("USB#VID_0000#SECRET") == "USB device VID_0000"
    assert clean_name("Fabrikam Dock #2") == "Fabrikam Dock #2"
    assert clean_name(r"\\?\ACPI\PNP0000\0") == "ACPI device PNP0000"
    assert clean_name("  Nice \x00 name ") == "Nice name"
    assert clean_name("") == "Unknown device"
    assert len(clean_name("x" * 500)) == 80
