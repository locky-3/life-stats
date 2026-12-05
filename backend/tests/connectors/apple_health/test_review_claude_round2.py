"""Round-2 regression tests from the ws-connectors-b review (claude): sleep grouping and Shortcuts totals."""

import json

import pytest

from statquest.connectors.apple_health import CONNECTOR
from statquest.contracts import ConnectorSettings, PushPayload

TZ = "Europe/Warsaw"


def _write(tmp_path, body: str):
    path = tmp_path / "export.xml"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<HealthData locale="en_US">\n' + body + "</HealthData>\n"
    )
    return path


RECORD = (
    '  <Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{source}" '
    'value="HKCategoryValueSleepAnalysis{value}" startDate="{start}" endDate="{end}"/>\n'
)


async def _sleep(tmp_path, records):
    body = "".join(
        RECORD.format(source=source, value=value, start=start, end=end)
        for source, value, start, end in records
    )
    health = CONNECTOR(ConnectorSettings({}, timezone=TZ))
    events = await health.handle_push(PushPayload("application/xml", {}, file_path=_write(tmp_path, body)))
    return [
        (event.end_ts.isoformat(), event.value) for event in events if event.kind == "sleep" and event.end_ts
    ]


async def test_consecutive_nights_and_afternoon_nap_stay_separate(tmp_path):
    sessions = await _sleep(
        tmp_path,
        [
            ("Watch", "AsleepCore", "2025-02-01 23:00:00 +0100", "2025-02-02 07:00:00 +0100"),
            ("Watch", "AsleepCore", "2025-02-02 15:00:00 +0100", "2025-02-02 15:30:00 +0100"),
            ("Watch", "AsleepCore", "2025-02-02 23:00:00 +0100", "2025-02-03 07:00:00 +0100"),
        ],
    )
    assert sessions == [
        ("2025-02-02T06:00:00+00:00", 480),
        ("2025-02-02T14:30:00+00:00", 30),
        ("2025-02-03T06:00:00+00:00", 480),
    ]


async def test_overlapping_sources_count_once_and_in_bed_or_awake_do_not_count(tmp_path):
    sessions = await _sleep(
        tmp_path,
        [
            ("Phone", "InBed", "2025-02-01 22:00:00 +0100", "2025-02-02 08:00:00 +0100"),
            ("Phone", "Asleep", "2025-02-01 22:30:00 +0100", "2025-02-02 06:00:00 +0100"),
            ("Watch", "AsleepCore", "2025-02-01 23:00:00 +0100", "2025-02-02 03:00:00 +0100"),
            ("Watch", "Awake", "2025-02-02 03:00:00 +0100", "2025-02-02 03:20:00 +0100"),
            ("Watch", "AsleepREM", "2025-02-02 03:20:00 +0100", "2025-02-02 07:00:00 +0100"),
        ],
    )
    # Union of asleep ranges 22:30-07:00; the 22:00-08:00 InBed range does not extend it.
    assert sessions == [("2025-02-02T06:00:00+00:00", 510)]


async def test_night_across_dst_change_uses_real_minutes(tmp_path):
    sessions = await _sleep(
        tmp_path,
        [
            ("Watch", "AsleepCore", "2025-03-29 23:00:00 +0100", "2025-03-30 01:00:00 +0100"),
            ("Watch", "AsleepCore", "2025-03-30 04:00:00 +0200", "2025-03-30 08:00:00 +0200"),
        ],
    )
    assert sessions == [("2025-03-30T06:00:00+00:00", 360)]


@pytest.mark.parametrize(
    "periods",
    [
        # Same local day written with an offset, in UTC, naive (STATQUEST_TIMEZONE) and basic-format offset.
        [
            ("2025-02-02T00:00:00+01:00", "2025-02-03T00:00:00+01:00"),
            ("2025-02-01T23:00:00Z", "2025-02-02T23:00:00Z"),
            ("2025-02-02T00:00:00", "2025-02-03T00:00:00"),
            ("2025-02-02T00:00:00+0100", "2025-02-03T00:00:00+0100"),
        ],
        # 23-hour and 25-hour DST days, with offsets and naive.
        [
            ("2025-03-30T00:00:00+01:00", "2025-03-31T00:00:00+02:00"),
            ("2025-03-30T00:00:00", "2025-03-31T00:00:00"),
        ],
        [
            ("2025-10-26T00:00:00+02:00", "2025-10-27T00:00:00+01:00"),
            ("2025-10-26T00:00:00", "2025-10-27T00:00:00"),
        ],
    ],
)
async def test_resent_period_total_keeps_its_identity_across_time_formats(periods):
    health = CONNECTOR(ConnectorSettings({}, timezone=TZ))
    ids = set()
    for value, (start, end) in enumerate(periods, start=1):
        sample = {"type": "steps", "value": value, "start": start, "end": end, "aggregate": True}
        body = json.dumps({"samples": [sample]}).encode()
        (event,) = await health.handle_push(PushPayload("application/json", {}, body=body))
        ids.add(event.source_event_id)
    assert len(ids) == 1
