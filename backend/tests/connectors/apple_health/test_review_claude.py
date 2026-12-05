"""Regression tests added by the ws-connectors-b review (claude).

Each test is `xfail(strict=True)`: it documents a defect in the current implementation and
will start failing (XPASS) once the defect is fixed, at which point the marker must be removed.
"""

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


@pytest.mark.xfail(
    strict=True,
    reason="review/claude #1: a short Awake bout before midnight splits one night into two sleep "
    "sessions, so part of the night is anchored to the day you went to bed (CONTRACTS §3.1).",
)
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

    tz = ZoneInfo(TZ)
    per_day: dict[date, float] = {}
    for event in events:
        assert event.kind == "sleep" and event.end_ts is not None
        day = event.end_ts.astimezone(tz).date()  # sleep is end-anchored
        per_day[day] = per_day.get(day, 0) + event.value
    # 80 min before the awake bout + 415 min after it: one night, woken up on Feb 2.
    assert per_day == {date(2025, 2, 2): 495}


@pytest.mark.xfail(
    strict=True,
    reason="review/claude #2: one record with an unsupported unit (here 'Cal', HKUnit.largeCalorie) "
    "raises KeyError and aborts the whole import with PayloadError instead of skipping/converting it.",
)
async def test_one_unsupported_unit_does_not_abort_the_whole_import(tmp_path):
    body = STEPS + (
        '  <Record type="HKQuantityTypeIdentifierActiveEnergyBurned" sourceName="Fake App" unit="Cal" '
        'value="12.5" startDate="2025-02-02 09:00:00 +0100" endDate="2025-02-02 09:10:00 +0100"/>\n'
    )
    health = CONNECTOR(ConnectorSettings({}, timezone=TZ))
    events = await health.handle_push(PushPayload("application/xml", {}, file_path=_write(tmp_path, body)))
    assert ("steps", 500) in [(event.kind, event.value) for event in events]
