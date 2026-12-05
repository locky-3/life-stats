"""A deterministic demo history with a local daily rhythm."""

import contextlib
from datetime import UTC, date, datetime, time, timedelta
from math import cos, pi
from random import Random
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from statquest.contracts import (
    METRIC_KINDS,
    AttributeValue,
    Connector,
    ConnectorConfigError,
    ConnectorMode,
    ConnectorSettings,
    Event,
    PullResult,
)

_REPOS = ("demo/lantern-cli", "demo/lichen-notes", "demo/atlas-garden")
_MUSIC = (
    ("Blue Hour", "Glass Orchard", "ambient"),
    ("Night Bus", "Harbor Signal", "jazz"),
    ("Paper Planes", "Chalk Atlas", "indie"),
)


def _midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(), tzinfo=zone).astimezone(UTC)


def _occasional_day(ordinal: int, pattern: str, chance: float) -> bool:
    rng = Random(f"{pattern}:{ordinal}")  # noqa: S311
    previous = Random(f"{pattern}:{ordinal - 1}")  # noqa: S311
    return rng.random() < chance or (previous.random() < chance and rng.random() < 0.4)


def _day_events(
    day: date,
    zone: ZoneInfo,
    fitness_peak: date,
    *,
    short_sleep_end: datetime | None,
    ensure_workout: bool,
) -> list[Event]:
    ordinal = day.toordinal()
    # Local, seeded randomness keeps the same readings across pulls.
    rng = Random(ordinal)  # noqa: S311
    weekday = day.weekday()
    weekend = weekday >= 5
    short_night = _occasional_day(ordinal, "short-night", 0.10)
    great_day = not short_night and _occasional_day(ordinal, "great-day", 0.11)
    sick = ordinal % 31 in {8, 9} and not great_day
    progress = max(0, min(1, 1 - (fitness_peak - day).days / 89))
    fitness = (1 - cos(pi * progress)) / 2
    coding_streak = ordinal % 28 in range(10, 17)
    repo = _REPOS[(ordinal // 7) % len(_REPOS)]
    events: list[Event] = []

    def at(hour: int, minute: int = 0) -> datetime:
        return datetime.combine(day, time(hour, minute), tzinfo=zone).astimezone(UTC)

    def add(
        kind: str,
        ts: datetime,
        value: float,
        *,
        end: datetime | None = None,
        attributes: dict[str, AttributeValue] | None = None,
        identifier: str | None = None,
    ) -> None:
        events.append(
            Event(
                source="mock",
                source_event_id=identifier or f"{day}:{kind}:{ts:%Y%m%dT%H%MZ}",
                kind=kind,
                ts=ts,
                end_ts=end,
                value=value,
                unit=METRIC_KINDS[kind].unit,
                attributes=attributes or {},
            )
        )

    short_minutes = rng.randint(310, 345)
    minutes = short_minutes if short_night else rng.randint(420, 465)
    if great_day:
        minutes = 505
    bedtime = datetime.combine(
        day - timedelta(days=1), time(22 if minutes >= 420 else 23, rng.randint(10, 40)), tzinfo=zone
    ).astimezone(UTC)
    midnight = _midnight(day, zone)
    wake = bedtime + timedelta(minutes=minutes)
    if short_sleep_end is not None:
        minutes = short_minutes
        wake = short_sleep_end
        bedtime = wake - timedelta(minutes=minutes)
    add("sleep", bedtime, minutes, end=wake, identifier=f"{day}:sleep")
    add("resting_hr", at(8), round(65 - 9 * fitness + 5 * short_night + 8 * sick + rng.gauss(0, 2)))
    add("hrv", at(8), round(40 + 24 * fitness - 14 * short_night - 12 * sick + rng.gauss(0, 3)))

    day_minutes = int((_midnight(day + timedelta(days=1), zone) - midnight).total_seconds() / 60)
    steps = 0
    for offset in range(0, day_minutes, 15):
        stamp = midnight + timedelta(minutes=offset)
        local = stamp.astimezone(zone)
        hour = local.hour + local.minute / 60
        occupied = hour < 7 or 13 <= hour < 17
        co2 = (545 if great_day else 680) + (100 if great_day else 490) * occupied
        add("co2", stamp, round(co2 + rng.gauss(0, 26)))

        if offset % 60 == 0:
            cycle = cos((hour - 15) * pi / 12)
            add("temperature", stamp, round(21.3 + 1.6 * cycle + rng.gauss(0, 0.3), 1))
            add("humidity", stamp, round(47 - 4 * cycle + rng.gauss(0, 1.2), 1))

            morning_peak = 11 if weekend else 8
            commute = 420 if int(hour) in {morning_peak, 17, 18} else 0
            active = (100 + 225 * fitness + commute) if 7 <= hour < 22 else 6
            scale = 2.25 if great_day else (0.32 if sick else 1.0)
            count = max(0, round(active * scale + rng.gauss(0, 0.20 * active)))
            steps += count
            add("steps", stamp, count)

    workout_min = 52 if great_day else round(28 + 20 * fitness + rng.randint(-4, 4))
    if ensure_workout or great_day or (weekday in {1, 3, 5} and not sick and not short_night):
        if ensure_workout:
            workout_min = max(30, workout_min)
        # The start time and ID are shared by the first-sync and seeded workout.
        start = at(16 if weekend else 18, 30)
        add(
            "workout",
            start,
            workout_min,
            end=start + timedelta(minutes=workout_min),
            attributes={"sport": "run", "distance_m": workout_min * 145, "calories": workout_min * 8},
        )

    if not sick and (not weekend or coding_streak or great_day):
        coding = 255 if great_day else round(rng.randint(104, 234) * (0.72 if short_night else 1))
        add("coding_time", at(16), coding, attributes={"language": "Python", "project": repo.split("/")[1]})
        add("deep_work", at(17), round(coding * rng.uniform(0.52, 0.77)))
        for index in range(2 if short_night else rng.randint(2, 6)):
            add("commit", at(10 + index, rng.randint(4, 55)), 1, attributes={"repo": repo})
        if coding_streak or weekday in {1, 3}:
            for index, action in enumerate(("opened", "reviewed", "merged")):
                add("pull_request", at(11 + 2 * index, 25), 1, attributes={"repo": repo, "action": action})

    if not sick:
        add("learning", at(19, 20), rng.randint(15, 50), attributes={"topic": "systems design"})
    for hour in (12, 19):
        track, artist, genre = rng.choice(_MUSIC)
        start = at(hour, 5)
        duration = rng.randint(12, 36)
        add(
            "music_listen",
            start,
            duration,
            end=start + timedelta(minutes=duration),
            attributes={"track": track, "artist": artist, "genre": genre},
        )
    add("distance", at(22), round(steps * 0.73))
    add("active_energy", at(22), round(steps * 0.056 + (160 if great_day else 0)))
    add("screen_time", at(22), rng.randint(60, 120) if great_day else rng.randint(160, 290))
    add("mood", at(21), 5 if great_day else (2 if short_night or sick else rng.choice([3, 4, 4])))
    return events


class MockConnector(Connector):
    id = "mock"
    display_name = "Demo Data"
    description = "Generate a synthetic activity history for your character."
    modes = frozenset({ConnectorMode.PULL})
    default_interval_minutes = 15
    docs_url = "docs/connectors/mock.md"

    def __init__(self, settings: ConnectorSettings) -> None:
        super().__init__(settings)
        try:
            self._zone = ZoneInfo(settings.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ConnectorConfigError("mock requires a valid IANA timezone") from None

    async def pull(self, since: datetime | None, state: dict[str, Any]) -> PullResult:
        now = datetime.now(UTC)
        today = now.astimezone(self._zone).date()
        yesterday = today - timedelta(days=1)
        earliest = today - timedelta(days=89)
        first_sync = since is None
        start = earliest
        if since is not None:
            start = max(earliest, min(today, since.astimezone(self._zone).date()))
        # Anchor the arc at the first pull to keep regenerated readings stable.
        fitness_peak = today
        stored_peak = state.get("fitness_peak")
        if isinstance(stored_peak, str):
            with contextlib.suppress(ValueError):
                fitness_peak = min(date.fromisoformat(stored_peak), today)
        next_state = {"fitness_peak": fitness_peak.isoformat()}
        short_sleep_end = None
        if first_sync:
            # Use elapsed time after local midnight so sleep starts yesterday even across DST.
            short_sleep_end = min(_midnight(today, self._zone) + timedelta(hours=4), now)
        else:
            stored_end = state.get("install_sleep_end")
            if isinstance(stored_end, str):
                with contextlib.suppress(ValueError):
                    wake = datetime.fromisoformat(stored_end)
                    if wake.tzinfo is not None and wake.astimezone(self._zone).date() == today:
                        short_sleep_end = wake
        if short_sleep_end is not None:
            # The seeded duration reproduces the same start and ID throughout the install day.
            next_state["install_sleep_end"] = short_sleep_end.isoformat()
        cutoff = now - timedelta(days=90)
        events: list[Event] = []
        for offset in range((today - start).days + 1):
            day = start + timedelta(days=offset)
            generated = _day_events(
                day,
                self._zone,
                fitness_peak,
                short_sleep_end=short_sleep_end if day == today else None,
                ensure_workout=first_sync and day == yesterday,
            )
            events.extend(
                event for event in generated if cutoff <= event.ts and (event.end_ts or event.ts) <= now
            )
        return PullResult(events, next_state)


CONNECTOR = MockConnector
