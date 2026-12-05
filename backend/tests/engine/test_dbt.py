"""dbt integration: raw_events -> stg_events -> daily_metrics, run in-process."""

from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path

import duckdb
import pytest

from statquest.contracts import SimpleDatabase
from statquest.engine.dbt_runner import DbtError, DbtRunner, end_anchored_kinds, validate_timezone
from tests.engine.conftest import insert_events, utc

pytestmark = pytest.mark.slow


def _daily(db: SimpleDatabase) -> dict[tuple[date, str], tuple[object, ...]]:
    with db.connect() as con:
        rows = con.execute(
            'SELECT day, kind, unit, "sum", "avg", "min", "max", "count" FROM daily_metrics'
        ).fetchall()
    return {(r[0], r[1]): tuple(r[2:]) for r in rows}


def _run(db: SimpleDatabase, tz: str) -> None:
    runner = DbtRunner(db.path, tz)
    try:
        with db.lock:
            runner.run()
    finally:
        runner.close()


def test_end_anchored_kinds_come_from_contract() -> None:
    assert end_anchored_kinds() == ["sleep"]


def test_validate_timezone() -> None:
    assert validate_timezone("Europe/Warsaw") == "Europe/Warsaw"
    for bad in ["Mars/Base", "UTC'; drop table raw_events; --", ""]:
        with pytest.raises(ValueError):
            validate_timezone(bad)


def test_daily_metrics_aggregates_and_sleep_anchor(db: SimpleDatabase) -> None:
    insert_events(
        db,
        [
            # two step samples on 2026-01-01 (UTC)
            ("s1", "steps", utc("2026-01-01T08:00:00+00:00"), None, 4000.0, "count"),
            ("s2", "steps", utc("2026-01-01T18:00:00+00:00"), None, 6000.0, "count"),
            # sleep 23:00 -> 07:00 counts toward the wake-up day (01-02)
            (
                "z1",
                "sleep",
                utc("2026-01-01T23:00:00+00:00"),
                utc("2026-01-02T07:00:00+00:00"),
                480.0,
                "minutes",
            ),
            # a nap without end_ts falls back to ts
            ("z2", "sleep", utc("2026-01-02T13:00:00+00:00"), None, 30.0, "minutes"),
            # a workout spanning midnight stays on its start day (start-anchored)
            (
                "w1",
                "workout",
                utc("2026-01-01T23:30:00+00:00"),
                utc("2026-01-02T00:30:00+00:00"),
                60.0,
                "minutes",
            ),
            # co2 samples: avg/min/max
            ("c1", "co2", utc("2026-01-02T09:00:00+00:00"), None, 600.0, "ppm"),
            ("c2", "co2", utc("2026-01-02T10:00:00+00:00"), None, 1200.0, "ppm"),
            ("c3", "co2", utc("2026-01-02T11:00:00+00:00"), None, 900.0, "ppm"),
            ("x1", "custom.pushups", utc("2026-01-02T11:00:00+00:00"), None, 20.0, "reps"),
        ],
    )
    _run(db, "UTC")
    daily = _daily(db)
    d1, d2 = date(2026, 1, 1), date(2026, 1, 2)
    assert daily[(d1, "steps")] == ("count", 10000.0, 5000.0, 4000.0, 6000.0, 2)
    assert daily[(d2, "sleep")] == ("minutes", 510.0, 255.0, 30.0, 480.0, 2)
    assert (d1, "sleep") not in daily
    assert daily[(d1, "workout")][1] == 60.0
    assert daily[(d2, "co2")] == ("ppm", 2700.0, 900.0, 600.0, 1200.0, 3)
    assert daily[(d2, "custom.pushups")] == ("reps", 20.0, 20.0, 20.0, 20.0, 1)
    assert len(daily) == 5


def test_timezone_decides_the_local_day(db: SimpleDatabase) -> None:
    insert_events(
        db,
        [
            # 23:30 UTC on Jan 1 = 00:30 Jan 2 in Warsaw (UTC+1)
            ("a", "steps", utc("2026-01-01T23:30:00+00:00"), None, 100.0, "count"),
            # 06:00 UTC on Jan 2 = 22:00 Jan 1 in Los Angeles; but Warsaw -> Jan 2
            ("b", "steps", utc("2026-01-02T06:00:00+00:00"), None, 10.0, "count"),
            # sleep ending 05:30 UTC Jan 2 = 06:30 Warsaw (Jan 2) / 21:30 LA (Jan 1)
            (
                "z",
                "sleep",
                utc("2026-01-01T22:00:00+00:00"),
                utc("2026-01-02T05:30:00+00:00"),
                450.0,
                "minutes",
            ),
        ],
    )
    _run(db, "Europe/Warsaw")
    warsaw = _daily(db)
    assert warsaw[(date(2026, 1, 2), "steps")][1] == 110.0
    assert warsaw[(date(2026, 1, 2), "sleep")][1] == 450.0
    assert (date(2026, 1, 1), "steps") not in warsaw

    _run(db, "America/Los_Angeles")
    la = _daily(db)
    assert la[(date(2026, 1, 1), "steps")][1] == 110.0  # 15:30 and 22:00 local on Jan 1
    assert la[(date(2026, 1, 1), "sleep")][1] == 450.0


def test_stg_events_view_has_day(db: SimpleDatabase) -> None:
    insert_events(db, [("a", "steps", utc("2026-01-01T12:00:00+00:00"), None, 1.0, "count")])
    _run(db, "UTC")
    with db.connect() as con:
        assert con.execute("SELECT day FROM stg_events").fetchall() == [(date(2026, 1, 1),)]


def test_empty_raw_events_builds_empty_table(db: SimpleDatabase) -> None:
    _run(db, "UTC")
    assert _daily(db) == {}


def test_failure_is_raised_as_dbt_error(tmp_path: Path) -> None:
    db = SimpleDatabase(tmp_path / "no_schema.duckdb")  # raw_events does not exist
    runner = DbtRunner(db.path, "UTC")
    with pytest.raises(DbtError, match="dbt failed"), db.lock:
        runner.run()
    runner.close()


def test_missing_project_dir(tmp_path: Path, db: SimpleDatabase) -> None:
    runner = DbtRunner(db.path, "UTC", project_dir=tmp_path / "nope")
    with pytest.raises(DbtError, match="dbt project not found"):
        runner.run()


def test_dbt_releases_the_database_file(db: SimpleDatabase) -> None:
    insert_events(db, [("a", "steps", utc("2026-01-01T12:00:00+00:00"), None, 1.0, "count")])
    _run(db, "UTC")
    # A connection with a different configuration would fail if dbt-duckdb still held the file.
    con = duckdb.connect(str(db.path), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM daily_metrics").fetchone() == (1,)
    finally:
        con.close()
    # Another process can take the file lock.
    code = "import duckdb, sys; duckdb.connect(sys.argv[1]).execute('select 1').fetchall()"
    proc = subprocess.run(
        [sys.executable, "-c", code, str(db.path)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr


def test_runner_work_dir_is_private_and_cleaned_up(db: SimpleDatabase) -> None:
    runner = DbtRunner(db.path, "UTC")
    work = runner.work_dir
    assert (work / "profiles.yml").is_file()
    profile = (work / "profiles.yml").read_text()
    assert "keep_open: false" in profile
    assert str(db.path.resolve()) in profile
    runner.close()
    assert not work.exists()
