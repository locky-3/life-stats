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
    assert any(event.kind == "sleep" for event in later.events)


@pytest.mark.parametrize(("day", "hour"), [(19, 0), (20, 2), (25, 12), (26, 12)])
async def test_first_pull_guarantees_a_short_night_and_yesterdays_workout(day: int, hour: int) -> None:
    zone = ZoneInfo("Europe/Warsaw")
    now = datetime(2026, 10, day, hour, tzinfo=zone)
    yesterday = now.date() - timedelta(days=1)
    with time_machine.travel(now, tick=False):
        connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
        first = await connector.pull(None, {})
    [sleep] = [
        event
        for event in first.events
        if event.kind == "sleep" and event.end_ts and event.end_ts.astimezone(zone).date() == now.date()
    ]
    assert sleep.end_ts is not None
    assert sleep.end_ts <= now
    if hour < 4:
        assert sleep.end_ts == now
    else:
        assert 3 <= sleep.end_ts.astimezone(zone).hour <= 6
    assert (sleep.end_ts - sleep.ts).total_seconds() / 60 == sleep.value < 360
    assert sleep.ts.astimezone(zone).date() == yesterday
    [workout] = [
        event
        for event in first.events
        if event.kind == "workout" and event.ts.astimezone(zone).date() == yesterday
    ]
    assert workout.value >= 30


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
    fresh = await connector.pull(None, {})
    assert bounded.state == {key: value for key, value in fresh.state.items() if key != "install_sleep_end"}
    bounded_events = {event.source_event_id: event for event in bounded.events}
    fresh_events = {event.source_event_id: event for event in fresh.events}
    yesterday = today - timedelta(days=1)
    for event_id in bounded_events.keys() | fresh_events.keys():
        if bounded_events.get(event_id) != fresh_events.get(event_id):
            event = fresh_events[event_id]
            assert (event.kind, (event.end_ts or event.ts).astimezone(zone).date()) in {
                ("sleep", today),
                ("workout", yesterday),
            }


@time_machine.travel("2026-10-26T00:00:00Z", tick=False)
async def test_midnight_sleep_rolls_into_history_under_the_same_id() -> None:
    now = datetime.now(UTC)
    connector = CONNECTOR(ConnectorSettings({}))
    first = await connector.pull(None, {})
    [sleep] = [event for event in first.events if event.kind == "sleep" and event.end_ts == now]
    with time_machine.travel(now + timedelta(days=1), tick=False):
        later = await connector.pull(now, first.state)
    [historical] = [event for event in later.events if event.source_event_id == sleep.source_event_id]
    assert historical.end_ts is not None
    assert historical.end_ts.date() == now.date()
    assert historical.end_ts.hour >= 4
    assert historical != sleep


@time_machine.travel("2026-10-26T14:00:00Z", tick=False)
async def test_workout_guarantee_does_not_change_subsequent_replays() -> None:
    now = datetime.now(UTC)
    yesterday = now - timedelta(days=1)
    connector = CONNECTOR(ConnectorSettings({}))
    first = await connector.pull(None, {})
    [workout] = [
        event for event in first.events if event.kind == "workout" and event.ts.date() == yesterday.date()
    ]
    replay = await connector.pull(yesterday, first.state)
    assert not any(event.kind == "workout" and event.ts.date() == yesterday.date() for event in replay.events)
    # A rest day in the seed can keep the one workout from installation in an upsert-only store.
    upserted = {(event.source, event.source_event_id): event for event in [*first.events, *replay.events]}
    assert [
        event
        for event in upserted.values()
        if event.kind == "workout" and event.ts.date() == yesterday.date()
    ] == [workout]


@time_machine.travel("2026-11-01T14:00:00Z", tick=False)
async def test_guaranteed_workout_uses_the_seeded_workout_id() -> None:
    yesterday = datetime.now(UTC) - timedelta(days=1)
    connector = CONNECTOR(ConnectorSettings({}))
    first = await connector.pull(None, {})
    replay = await connector.pull(yesterday, first.state)
    [original] = [
        event for event in first.events if event.kind == "workout" and event.ts.date() == yesterday.date()
    ]
    [seeded] = [
        event for event in replay.events if event.kind == "workout" and event.ts.date() == yesterday.date()
    ]
    assert original.source_event_id == seeded.source_event_id


async def test_thirty_days_of_hourly_upserts_follow_seeded_workout_and_sleep_patterns() -> None:
    zone = ZoneInfo("Europe/Warsaw")
    start = datetime(2026, 10, 10, tzinfo=zone).astimezone(UTC)
    end = datetime(2026, 11, 9, tzinfo=zone).astimezone(UTC)
    # Step through elapsed hours, including both occurrences of the repeated local hour.
    hours = (end - start) // timedelta(hours=1)
    assert hours == 30 * 24 + 1
    connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
    with time_machine.travel(start, tick=False) as clock:
        since = start
        result = await connector.pull(None, {})
        stored = {(event.source, event.source_event_id): event for event in result.events}
        for hour in range(1, hours + 1):
            now = start + timedelta(hours=hour)
            clock.move_to(now)
            result = await connector.pull(since, result.state)
            assert all((event.end_ts or event.ts) <= now for event in result.events)
            stored.update(((event.source, event.source_event_id), event) for event in result.events)
            since = now
        fresh = await connector.pull(None, {})

    live_workouts = {
        event.ts.astimezone(zone).date()
        for event in stored.values()
        if event.kind == "workout" and start <= event.ts < end
    }
    fresh_workouts = {
        event.ts.astimezone(zone).date()
        for event in fresh.events
        if event.kind == "workout" and start <= event.ts < end
    }
    # A fresh pull may add its one guaranteed workout on the final day of this window.
    assert live_workouts <= fresh_workouts
    assert len(fresh_workouts) - len(live_workouts) <= 1

    def completed_nights(events: list[Event]) -> dict[str, Event]:
        return {
            event.source_event_id: event
            for event in events
            if event.kind == "sleep" and event.end_ts and start <= event.end_ts < end
        }

    assert len(completed_nights(list(stored.values()))) == 30
    assert completed_nights(list(stored.values())) == completed_nights(fresh.events)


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


@pytest.mark.parametrize(("day", "hour"), [(1, 14), (8, 14), (15, 14), (22, 14), (25, 2)])
async def test_install_day_short_night_survives_the_next_scheduled_pull(day: int, hour: int) -> None:
    zone = ZoneInfo("Europe/Warsaw")
    installed = datetime(2026, 10, day, hour, tzinfo=zone)
    connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
    with time_machine.travel(installed, tick=False) as clock:
        first = await connector.pull(None, {})
        stored = {(event.source, event.source_event_id): event for event in first.events}
        clock.move_to(installed + timedelta(minutes=15))
        later = await connector.pull(installed, first.state)
        stored.update(((event.source, event.source_event_id), event) for event in later.events)
    [last_night] = [
        event
        for event in stored.values()
        if event.kind == "sleep"
        and event.end_ts is not None
        and event.end_ts.astimezone(zone).date() == installed.date()
    ]
    assert last_night.value < 360
    [original] = [event for event in first.events if event.source_event_id == last_night.source_event_id]
    assert last_night == original
    assert last_night in later.events


async def test_install_day_short_night_lasts_all_day_and_reverts_to_the_seed_after_midnight() -> None:
    zone = ZoneInfo("Europe/Warsaw")
    installed = datetime(2026, 10, 1, 10, tzinfo=zone)
    connector = CONNECTOR(ConnectorSettings({}, timezone=zone.key))
    with time_machine.travel(installed, tick=False) as clock:
        result = await connector.pull(None, {})
        [short] = [event for event in result.events if event.source_event_id == "2026-10-01:sleep"]
        assert short.value < 360
        since = installed
        for later in (installed + timedelta(minutes=15), datetime(2026, 10, 1, 23, 50, tzinfo=zone)):
            clock.move_to(later)
            result = await connector.pull(since, result.state)
            since = later
            assert short in result.events
        clock.move_to(datetime(2026, 10, 2, 0, 5, tzinfo=zone))
        after_midnight = await connector.pull(since, result.state)
        fresh = await connector.pull(None, {})
    assert "install_sleep_end" not in after_midnight.state
    [restored] = [event for event in after_midnight.events if event.source_event_id == "2026-10-01:sleep"]
    [seeded] = [event for event in fresh.events if event.source_event_id == "2026-10-01:sleep"]
    assert restored == seeded
    assert restored.value >= 360
