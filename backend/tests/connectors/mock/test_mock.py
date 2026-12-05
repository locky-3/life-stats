import itertools
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from statistics import mean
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


@time_machine.travel("2026-03-29T22:15:00Z", tick=False)
async def test_incremental_is_today_so_far_in_configured_timezone() -> None:
    connector = CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))
    now = datetime.now(UTC)
    first = await connector.pull(None, {})
    incremental = await connector.pull(now - timedelta(minutes=10), first.state)
    matching = [
        event
        for event in first.events
        if (event.end_ts or event.ts).astimezone(ZoneInfo("Europe/Warsaw")).date() == date(2026, 3, 30)
    ]
    assert incremental.events == matching
    assert {event.kind for event in incremental.events} == {
        "co2",
        "temperature",
        "humidity",
        "steps",
        "sleep",
    }
    with time_machine.travel("2026-03-30T08:30:00Z", tick=False):
        later = await connector.pull(now, incremental.state)
    assert len(later.events) > len(incremental.events)
    assert {event.source_event_id: event for event in later.events}.items() >= {
        event.source_event_id: event for event in incremental.events
    }.items()


@pytest.mark.parametrize("day", [19, 20, 25, 26])
async def test_todays_sleep_and_yesterdays_workout_are_guaranteed_at_midnight(day: int) -> None:
    zone = ZoneInfo("Europe/Warsaw")
    midnight = datetime(2026, 10, day, 0, tzinfo=zone)
    with time_machine.travel(midnight, tick=False):
        connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
        since = midnight - timedelta(days=1)
        first = await connector.pull(since, {})
    with time_machine.travel(midnight + timedelta(hours=20), tick=False):
        later = await connector.pull(since, first.state)
    [sleep] = [event for event in first.events if event.kind == "sleep" and event.end_ts == midnight]
    assert sleep.value < 360
    assert sleep.ts.astimezone(zone).date() == since.date()
    assert any(
        event.kind == "workout" and event.ts.astimezone(zone).date() == since.date() and event.value >= 30
        for event in first.events
    )
    assert {event.source_event_id: event for event in later.events}.items() >= {
        event.source_event_id: event for event in first.events
    }.items()


@time_machine.travel("2026-10-26T14:00:00Z", tick=False)
async def test_incremental_backfills_every_missed_local_day_within_the_limit() -> None:
    zone = ZoneInfo("Europe/Warsaw")
    now = datetime.now(UTC)
    today = now.astimezone(zone).date()
    connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
    resumed = await connector.pull(now - timedelta(days=4), {})
    assert {event.ts.astimezone(zone).date() for event in resumed.events if event.kind == "co2"} == {
        today - timedelta(days=offset) for offset in range(5)
    }
    bounded = await connector.pull(now - timedelta(days=100), {})
    assert bounded == await connector.pull(None, {})


@time_machine.travel("2026-10-26T00:00:00Z", tick=False)
async def test_midnight_sleep_rolls_into_history_under_the_same_id() -> None:
    now = datetime.now(UTC)
    connector = CONNECTOR(ConnectorSettings({}))
    first = await connector.pull(now, {})
    [sleep] = [event for event in first.events if event.kind == "sleep"]
    with time_machine.travel(now + timedelta(days=1), tick=False):
        later = await connector.pull(now, first.state)
    [historical] = [event for event in later.events if event.source_event_id == sleep.source_event_id]
    assert historical.end_ts is not None
    assert historical.end_ts.date() == now.date()
    assert historical.end_ts.hour >= 4
    assert historical != sleep


@time_machine.travel("2026-10-26T14:00:00Z", tick=False)
async def test_backfill_has_occasional_clustered_extremes_and_a_gradual_fitness_gain() -> None:
    connector = CONNECTOR(ConnectorSettings({}))
    events = (await connector.pull(None, {})).events
    historical_sleep = [event for event in events if event.kind == "sleep"][:-1]
    short_nights = [
        event.end_ts.date() for event in historical_sleep if event.end_ts is not None and event.value < 360
    ]
    great_days = [event.ts.date() for event in events if event.kind == "mood" and event.value == 5]
    for dates in (short_nights, great_days):
        assert 0.08 <= len(dates) / len(historical_sleep) <= 0.18
        gaps = {(later - earlier).days for earlier, later in itertools.pairwise(dates)}
        assert 1 in gaps
        assert len(gaps) >= 3

    hrv = [event.value for event in events if event.kind == "hrv"]
    first, middle, last = (mean(hrv[start : start + 30]) for start in range(0, 90, 30))
    assert first + 4 < middle < last - 4


def test_bad_timezone_is_a_configuration_error() -> None:
    with pytest.raises(ConnectorConfigError, match="timezone"):
        CONNECTOR(ConnectorSettings({}, timezone="Invalid/Timezone"))
