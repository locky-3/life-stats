"""recompute() must take < 10 s for one year of data (CONTRACTS.md §6)."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest

from statquest.contracts import SimpleDatabase
from statquest.engine.service import EngineGameService
from tests.engine.conftest import fixed_clock

pytestmark = pytest.mark.slow

START = date(2025, 12, 1)
DAYS = 365

# (kind, unit, events per day, value expression over the row index i)
SERIES: list[tuple[str, str, int, str]] = [
    ("steps", "count", 16, "200 + (i * 37) % 900"),
    ("co2", "ppm", 144, "500 + (i * 13) % 900"),
    ("temperature", "celsius", 48, "19 + (i % 7)"),
    ("humidity", "percent", 48, "35 + (i % 30)"),
    ("resting_hr", "bpm", 1, "55 + (i % 15)"),
    ("hrv", "ms", 1, "40 + (i % 40)"),
    ("commit", "count", 5, "1"),
    ("pull_request", "count", 1, "i % 2"),
    ("coding_time", "minutes", 4, "20 + (i * 7) % 60"),
    ("deep_work", "minutes", 2, "30 + (i * 11) % 90"),
    ("workout", "minutes", 1, "(i * 17) % 70"),
    ("screen_time", "minutes", 1, "120 + (i * 29) % 300"),
    ("learning", "minutes", 1, "(i * 5) % 45"),
    ("mood", "score", 1, "1 + i % 5"),
]


def _seed_year(db: SimpleDatabase) -> int:
    with db.connect() as con:
        for kind, unit, per_day, value in SERIES:
            n = per_day * DAYS
            step_minutes = 1440 // per_day
            con.execute(
                "INSERT INTO raw_events (source, source_event_id, kind, ts, end_ts, value, unit) "
                f"SELECT 'perf', '{kind}-' || i, '{kind}', "
                f"TIMESTAMPTZ '{START.isoformat()} 00:00:00+00' "
                f"+ to_minutes(CAST(i * {step_minutes} AS BIGINT)), "
                f"NULL, {value}, '{unit}' FROM range({n}) t(i)"
            )
        # one sleep per night, 23:00 -> 05:00..09:00 next morning
        con.execute(
            "INSERT INTO raw_events (source, source_event_id, kind, ts, end_ts, value, unit) "
            "SELECT 'perf', 'sleep-' || i, 'sleep', "
            f"TIMESTAMPTZ '{START.isoformat()} 23:00:00+00' + to_days(CAST(i AS INTEGER)), "
            f"TIMESTAMPTZ '{START.isoformat()} 23:00:00+00' + to_days(CAST(i AS INTEGER)) "
            "+ to_minutes(CAST(300 + (i * 23) % 240 AS BIGINT)), "
            "300 + (i * 23) % 240, 'minutes' FROM range(365) t(i)"
        )
        row = con.execute("SELECT count(*) FROM raw_events").fetchone()
    assert row is not None
    return int(row[0])


def test_recompute_one_year_under_10s(db: SimpleDatabase, rules_file: Path) -> None:
    n_events = _seed_year(db)
    assert n_events > 100_000
    today = START + timedelta(days=DAYS - 1)
    svc = EngineGameService(db, rules_file, "Europe/Warsaw", clock=fixed_clock(today))

    t0 = time.perf_counter()
    res = svc.recompute()
    cold = time.perf_counter() - t0
    assert res.ok, res.error
    assert res.days_computed >= DAYS
    assert cold < 10, f"cold recompute took {cold:.1f}s"

    t0 = time.perf_counter()
    assert svc.recompute().ok
    warm = time.perf_counter() - t0
    assert warm < 10, f"warm recompute took {warm:.1f}s"

    ch = svc.character()
    assert ch.level > 10
    assert len(svc.history(today - timedelta(days=365), today)) >= DAYS
    print(f"\n1 year: {n_events} events, cold {cold:.2f}s, warm {warm:.2f}s")


def test_reads_stay_fast_for_one_year(db: SimpleDatabase, rules_file: Path) -> None:
    """Stored-day reads, the first on-the-fly read after midnight (one evaluation of the year, then
    cached) and far-future reads (exact fast-forward) stay interactive."""
    _seed_year(db)
    today = START + timedelta(days=DAYS - 1)
    now = {"day": today}
    svc = EngineGameService(db, rules_file, "Europe/Warsaw", clock=lambda: now["day"])
    assert svc.recompute().ok

    def timed(fn: Callable[[], object]) -> float:
        t0 = time.perf_counter()
        fn()
        return time.perf_counter() - t0

    stored = timed(lambda: (svc.character(), svc.history(today - timedelta(days=365), today)))
    now["day"] = today + timedelta(days=1)  # after midnight, before the next recompute
    first = timed(lambda: svc.history(today - timedelta(days=365), now["day"]))
    cached = timed(lambda: (svc.character(today), svc.stat_breakdown("STR", today), svc.quests(today)))
    far = timed(lambda: svc.character(date(9999, 12, 31)))
    future = timed(lambda: svc.buffs(now["day"] + timedelta(days=30)))
    print(
        f"\nreads: stored {stored:.2f}s, first after midnight {first:.2f}s, cached {cached:.2f}s, "
        f"9999-12-31 {far:.2f}s, +30 days {future:.2f}s"
    )
    assert stored < 1
    assert first < 5
    assert cached < 1
    assert far < 5
    assert future < 5
