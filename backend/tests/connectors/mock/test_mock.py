from collections import Counter
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import time_machine

from statquest.connectors.mock import CONNECTOR
from statquest.contracts import METRIC_KINDS, ConnectorConfigError, ConnectorMode, ConnectorSettings, Event


@time_machine.travel("2026-10-26T14:00:00Z", tick=False)
async def test_backfill_is_bounded_valid_and_covers_all_metrics() -> None:
    zone = ZoneInfo("Europe/Warsaw")
    now = datetime.now(UTC)
    connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
    assert connector.modes == {ConnectorMode.PULL}
    assert connector.is_configured({})
    assert connector.default_interval_minutes == 15
    first = await connector.pull(None, {})
    repeated = await connector.pull(None, {})
    assert first.events == repeated.events
    assert {event.kind for event in first.events} == METRIC_KINDS.keys()
    assert len(first.events) < 50_000
    assert len({event.source_event_id for event in first.events}) == len(first.events)
    assert all(event.ts.astimezone(UTC) <= now for event in first.events)
    assert all((event.end_ts or event.ts).astimezone(UTC) <= now for event in first.events)
    assert all(event.ts.astimezone(UTC) >= now - timedelta(days=90) for event in first.events)
    assert all(Event.model_validate(event.model_dump()) == event for event in first.events)

    dst_day = date(2026, 10, 25)
    counts = Counter(event.kind for event in first.events if event.ts.astimezone(zone).date() == dst_day)
    assert counts["steps"] == 25
    assert counts["co2"] == 100
    sleep = [event for event in first.events if event.kind == "sleep"]
    for event in sleep:
        assert event.end_ts is not None
        assert event.ts.astimezone(zone).date() < event.end_ts.astimezone(zone).date()
        assert (event.end_ts - event.ts).total_seconds() / 60 == event.value

    assert any(event.value >= 480 for event in sleep[-7:])


@time_machine.travel("2026-03-29T22:15:00Z", tick=False)
async def test_incremental_is_today_so_far_in_configured_timezone() -> None:
    connector = CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))
    now = datetime.now(UTC)
    first = await connector.pull(None, {})
    incremental = await connector.pull(now - timedelta(hours=4), first.state)
    matching = [
        event
        for event in first.events
        if (event.end_ts or event.ts).astimezone(ZoneInfo("Europe/Warsaw")).date() == date(2026, 3, 30)
    ]
    assert incremental.events == matching
    assert {event.kind for event in incremental.events} == {"co2", "temperature", "humidity", "steps"}
    with time_machine.travel("2026-03-30T08:30:00Z", tick=False):
        later = await connector.pull(now, incremental.state)
    assert len(later.events) > len(incremental.events)
    assert {event.source_event_id: event for event in later.events}.items() >= {
        event.source_event_id: event for event in incremental.events
    }.items()


@pytest.mark.parametrize("day", range(19, 25))
async def test_a_completed_short_night_is_present_in_the_last_three_days(day: int) -> None:
    zone = ZoneInfo("Europe/Warsaw")
    with time_machine.travel(datetime(2026, 10, day, 0, tzinfo=zone), tick=False):
        connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
        events = (await connector.pull(None, {})).events
    assert any(
        event.kind == "sleep"
        and event.end_ts is not None
        and day - 3 <= event.end_ts.astimezone(zone).day < day
        and event.value < 360
        for event in events
    )


def test_bad_timezone_is_a_configuration_error() -> None:
    with pytest.raises(ConnectorConfigError, match="timezone"):
        CONNECTOR(ConnectorSettings({}, timezone="Invalid/Timezone"))
