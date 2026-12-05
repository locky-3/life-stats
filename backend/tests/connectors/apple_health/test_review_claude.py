"""Regression tests from the ws-connectors-b review."""

from datetime import date
from zoneinfo import ZoneInfo

import pytest

from statquest.connectors.apple_health import CONNECTOR
from statquest.contracts import ConnectorSettings, PushPayload

TZ = "Europe/Warsaw"

HEADER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    "<!DOCTYPE HealthData [\n"
    "  <!ELEMENT HealthData (Record|Workout|ExportDate)*>\n"
    "  <!ATTLIST Record type CDATA #REQUIRED>\n"
    "]>\n"
    '<HealthData locale="en_US">\n'
)
SLEEP = (
    '  <Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="Fake Watch" '
    'value="HKCategoryValueSleepAnalysis{value}" startDate="{start}" endDate="{end}"/>\n'
)
STEPS = (
    '  <Record type="HKQuantityTypeIdentifierStepCount" sourceName="Fake Phone" unit="count" '
    'value="500" startDate="2025-02-02 09:00:00 +0100" endDate="2025-02-02 09:10:00 +0100"/>\n'
)


def _write(tmp_path, body: str):
    path = tmp_path / "export.xml"
    path.write_text(HEADER + body + "</HealthData>\n")
    return path


async def test_night_with_awake_bout_before_midnight_counts_toward_wake_day(tmp_path):
    body = "".join(
        SLEEP.format(value=value, start=start, end=end)
        for value, start, end in [
            ("AsleepCore", "2025-02-01 22:30:00 +0100", "2025-02-01 23:50:00 +0100"),
            ("Awake", "2025-02-01 23:50:00 +0100", "2025-02-02 00:05:00 +0100"),
            ("AsleepCore", "2025-02-02 00:05:00 +0100", "2025-02-02 07:00:00 +0100"),
        ]
    )
    health = CONNECTOR(ConnectorSettings({}, timezone=TZ))
    events = await health.handle_push(PushPayload("application/xml", {}, file_path=_write(tmp_path, body)))

    assert len(events) == 1
    tz = ZoneInfo(TZ)
    per_day: dict[date, float] = {}
    for event in events:
        assert event.kind == "sleep" and event.end_ts is not None
        day = event.end_ts.astimezone(tz).date()  # sleep is end-anchored
        per_day[day] = per_day.get(day, 0) + event.value
    # 80 min before the awake bout + 415 min after it: one night, woken up on Feb 2.
    assert per_day == {date(2025, 2, 2): 495}


async def test_sleep_gap_limit_is_inclusive(tmp_path):
    body = "".join(
        SLEEP.format(value="AsleepCore", start=start, end=end)
        for start, end in [
            ("2025-02-01 22:00:00 +0100", "2025-02-02 02:00:00 +0100"),
            ("2025-02-02 04:00:00 +0100", "2025-02-02 07:00:00 +0100"),
            ("2025-02-02 09:00:01 +0100", "2025-02-02 09:15:01 +0100"),
        ]
    )
    health = CONNECTOR(ConnectorSettings({}, timezone=TZ))
    events = await health.handle_push(PushPayload("application/xml", {}, file_path=_write(tmp_path, body)))
    assert [event.value for event in events] == [420, 15]
    assert events[0].end_ts is not None
    assert events[0].end_ts.astimezone(ZoneInfo(TZ)).hour == 7


async def test_one_unsupported_unit_does_not_abort_the_whole_import(tmp_path, caplog):
    body = "".join(
        [
            STEPS.replace('unit="count"', 'unit="unknown-unit"'),
            STEPS.replace('value="500"', 'value="not-a-number"'),
            STEPS.replace('endDate="2025-02-02 09:10', 'endDate="2025-02-02 08:10'),
            STEPS.replace('value="500"', 'value="inf"'),
            STEPS,
        ]
    )
    health = CONNECTOR(ConnectorSettings({}, timezone=TZ))
    events = await health.handle_push(PushPayload("application/xml", {}, file_path=_write(tmp_path, body)))
    assert [(event.kind, event.value) for event in events] == [("steps", 500)]
    assert caplog.messages == ["Apple Health export skipped 4 malformed records"]


async def test_export_converts_calories_and_yards(tmp_path, caplog):
    record = (
        '  <Record type="HKQuantityTypeIdentifier{kind}" sourceName="Fake App" unit="{unit}" '
        'value="{value}" startDate="2025-02-02 09:00:00 +0100" endDate="2025-02-02 09:10:00 +0100"/>\n'
    )
    body = "".join(
        record.format(kind=kind, unit=unit, value=value)
        for kind, unit, value in [
            ("ActiveEnergyBurned", "Cal", 12.5),
            ("ActiveEnergyBurned", "cal", 500),
            ("DistanceWalkingRunning", "yd", 100),
        ]
    )
    health = CONNECTOR(ConnectorSettings({}, timezone=TZ))
    events = await health.handle_push(PushPayload("application/xml", {}, file_path=_write(tmp_path, body)))
    assert [(event.kind, event.value, event.unit) for event in events] == [
        ("active_energy", 13, "kcal"),
        ("distance", pytest.approx(91.44), "meters"),
    ]
    assert not caplog.messages
