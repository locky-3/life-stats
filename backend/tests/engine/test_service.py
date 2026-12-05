"""GameService: recompute -> game_* tables -> every protocol method returns valid schemas."""

from __future__ import annotations

import os
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from statquest.api import schemas
from statquest.contracts import GameService, RulesValidationError, SimpleDatabase
from statquest.engine import service as service_mod
from statquest.engine.service import EngineGameService, create_game_service
from tests.engine.conftest import fixed_clock, insert_events, utc

pytestmark = pytest.mark.slow

TODAY = date(2026, 1, 3)  # a Saturday


@pytest.fixture
def svc(db: SimpleDatabase, rules_file: Path) -> EngineGameService:
    return EngineGameService(db, rules_file, "Europe/Warsaw", clock=fixed_clock(TODAY))


def _seed(db: SimpleDatabase) -> None:
    insert_events(
        db,
        [
            # Jan 2: a short night (5h, woke up in Warsaw on Jan 2), steps, commits
            (
                "z1",
                "sleep",
                utc("2026-01-01T23:00:00+00:00"),
                utc("2026-01-02T04:00:00+00:00"),
                300.0,
                "minutes",
            ),
            ("s1", "steps", utc("2026-01-02T12:00:00+00:00"), None, 9000.0, "count"),
            ("c1", "commit", utc("2026-01-02T10:00:00+00:00"), None, 1.0, "count"),
            ("c2", "commit", utc("2026-01-02T11:00:00+00:00"), None, 1.0, "count"),
            # Jan 3 (today): a long night, deep work
            (
                "z2",
                "sleep",
                utc("2026-01-02T22:00:00+00:00"),
                utc("2026-01-03T06:00:00+00:00"),
                480.0,
                "minutes",
            ),
            ("d1", "deep_work", utc("2026-01-03T08:00:00+00:00"), None, 150.0, "minutes"),
            ("co", "co2", utc("2026-01-03T08:00:00+00:00"), None, 1300.0, "ppm"),
        ],
    )


def test_factory_returns_game_service(db: SimpleDatabase, rules_file: Path) -> None:
    svc = create_game_service(db, rules_file, "UTC", character_name="Ada")
    assert isinstance(svc, GameService)
    assert svc.character().name == "Ada"


def test_invalid_timezone_is_rejected(db: SimpleDatabase, rules_file: Path) -> None:
    with pytest.raises(ValueError, match="timezone"):
        create_game_service(db, rules_file, "Not/AZone")


def test_reads_before_any_recompute_return_zero_state(svc: EngineGameService) -> None:
    ch = svc.character()
    assert (ch.level, ch.total_xp, ch.xp_for_next_level, ch.as_of) == (1, 0, 100, TODAY)
    assert ch.name == "Adventurer"
    assert [s.id for s in ch.stats] == ["STR", "VIT", "INT", "FOCUS", "ENV"]
    assert all(s.value == 0 and s.level == 1 for s in ch.stats)
    assert [s.id for s in ch.streaks] == ["well_rested", "daily_walker", "code_daily", "deep_focus"]
    assert ch.active_buffs == []
    bd = svc.stat_breakdown("VIT")
    assert bd.value == 0 and bd.explanation and bd.inputs[0].raw_value is None
    assert sum(i.weight for i in bd.inputs) == pytest.approx(1.0)
    assert svc.history(TODAY - timedelta(days=30), TODAY) == []
    assert svc.daily_metrics(TODAY - timedelta(days=30), TODAY) == []
    assert svc.buffs() == []
    assert all(not a.unlocked and a.progress == 0 for a in svc.achievements())
    quests = svc.quests()
    assert quests and all(not q.completed for q in quests)
    # Saturday: weekday-only quests are not offered
    assert "ship_it" not in {q.id for q in quests}


def test_recompute_and_every_read_method(db: SimpleDatabase, svc: EngineGameService) -> None:
    _seed(db)
    res = svc.recompute()
    assert isinstance(res, schemas.RecomputeResult)
    assert res.ok, res.error
    assert res.days_computed == 2  # Jan 2 .. Jan 3
    assert res.finished_at >= res.started_at

    ch = svc.character()
    assert isinstance(ch, schemas.Character)
    assert ch.as_of == TODAY
    assert ch.total_xp > 0 and ch.xp_today > 0
    assert ch.level >= 1
    buff_ids = {b.id for b in ch.active_buffs}
    assert {"well_rested", "in_the_zone", "stuffy_air"} <= buff_ids
    assert "sleep_deprived" not in buff_ids
    focus = next(s for s in ch.stats if s.id == "FOCUS")
    assert {m.buff_id for m in focus.modifiers} == {"in_the_zone", "stuffy_air"}
    streaks = {s.id: s for s in ch.streaks}
    assert streaks["well_rested"].active_today and streaks["well_rested"].current == 0

    yesterday = svc.character(TODAY - timedelta(days=1))
    assert {b.id for b in yesterday.active_buffs} == {"sleep_deprived"}
    assert yesterday.total_xp < ch.total_xp

    buffs = svc.buffs(TODAY - timedelta(days=1))
    assert [b.id for b in buffs] == ["sleep_deprived"]
    assert buffs[0].reason == "Slept 5h (< 6h)"
    assert buffs[0].affected_stats == ["INT", "FOCUS"]
    assert all(isinstance(b, schemas.Buff) for b in buffs)

    bd = svc.stat_breakdown("INT", TODAY - timedelta(days=1))
    assert isinstance(bd, schemas.StatBreakdown)
    assert bd.modifiers[0].buff_id == "sleep_deprived"
    assert any("Sleep Deprived" in line for line in bd.explanation)
    assert any(line.startswith("Commits 2 vs target 5") for line in bd.explanation)
    commit_input = next(i for i in bd.inputs if i.metric == "commit")
    assert (commit_input.raw_value, commit_input.score) == (2.0, 0.4)
    with pytest.raises(KeyError):
        svc.stat_breakdown("LUCK")

    hist = svc.history(TODAY - timedelta(days=10), TODAY)
    assert [h.day for h in hist] == [TODAY - timedelta(days=1), TODAY]
    assert hist[0].buffs == ["sleep_deprived"]
    assert set(hist[1].stats) == {"STR", "VIT", "INT", "FOCUS", "ENV"}
    assert hist[-1].total_xp == ch.total_xp

    dm = svc.daily_metrics(TODAY - timedelta(days=10), TODAY, ["sleep"])
    assert [(m.day, m.sum) for m in dm] == [(TODAY - timedelta(days=1), 300.0), (TODAY, 480.0)]
    assert len(svc.daily_metrics(TODAY, TODAY)) == 3

    quests = {q.id: q for q in svc.quests(TODAY - timedelta(days=1))}  # Friday
    assert quests["walk_8k"].completed and quests["walk_8k"].progress == 9000
    assert quests["ship_it"].completed and quests["ship_it"].unit == "count"
    assert not quests["sleep_7h"].completed

    ach = {a.id: a for a in svc.achievements()}
    assert ach["first_commit"].unlocked and ach["first_commit"].unlocked_on == TODAY - timedelta(days=1)
    assert 0 < ach["hundred_commits"].progress < 1


def test_future_day_carries_last_state_forward(db: SimpleDatabase, svc: EngineGameService) -> None:
    _seed(db)
    assert svc.recompute().ok
    later = TODAY + timedelta(days=3)
    ch = svc.character(later)
    assert ch.as_of == later
    assert ch.total_xp == svc.character().total_xp
    assert ch.xp_today == 0 and ch.active_buffs == []
    bd = svc.stat_breakdown("STR", later)
    assert bd.explanation[0].startswith("Showing the last computed day (2026-01-03)")
    early = svc.character(TODAY - timedelta(days=30))
    assert early.total_xp == 0 and early.level == 1


def test_character_name_override(db: SimpleDatabase, rules_file: Path) -> None:
    svc = EngineGameService(db, rules_file, "UTC", "Grace", clock=fixed_clock(TODAY))
    assert svc.recompute().ok
    assert svc.character().name == "Grace"


# --- rules: read, validate, save -------------------------------------------------------


def test_rules_text_and_validate(svc: EngineGameService, rules_file: Path, default_rules_text: str) -> None:
    assert svc.rules_text() == default_rules_text
    assert svc.validate_rules(default_rules_text) == []
    assert svc.validate_rules("version: 1\nstats: []\n") == ["stats: must have at least 1 item(s)"]
    rules_file.unlink()
    assert svc.rules_text() == ""


def test_save_rules_writes_atomically_and_recomputes(
    db: SimpleDatabase, svc: EngineGameService, rules_file: Path, default_rules_text: str
) -> None:
    _seed(db)
    new_text = default_rules_text.replace("name: Adventurer", "name: Sir Steps")
    svc.save_rules(new_text)
    assert rules_file.read_text(encoding="utf-8") == new_text
    assert svc.character().name == "Sir Steps"  # recomputed with the new rules
    assert svc.character().total_xp > 0
    leftovers = [p.name for p in rules_file.parent.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_save_rules_invalid_leaves_file_untouched(
    svc: EngineGameService, rules_file: Path, default_rules_text: str
) -> None:
    with pytest.raises(RulesValidationError) as exc:
        svc.save_rules("version: 1\nstats:\n  - id: bad\n")
    assert any(e.startswith("stats[0].id: must match") for e in exc.value.errors)
    assert rules_file.read_text(encoding="utf-8") == default_rules_text


def test_save_rules_failed_write_keeps_old_file(
    svc: EngineGameService, rules_file: Path, default_rules_text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(src: Any, dst: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(service_mod.os, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        svc.save_rules(default_rules_text.replace("Adventurer", "Changed"))
    assert rules_file.read_text(encoding="utf-8") == default_rules_text
    assert [p.name for p in rules_file.parent.iterdir() if p.name.endswith(".tmp")] == []


def test_save_rules_creates_missing_directory(
    db: SimpleDatabase, tmp_path: Path, default_rules_text: str
) -> None:
    path = tmp_path / "nested" / "rules.yaml"
    svc = EngineGameService(db, path, "UTC", clock=fixed_clock(TODAY))
    svc.save_rules(default_rules_text)
    assert path.read_text(encoding="utf-8") == default_rules_text
    assert os.stat(path).st_size > 0


# --- failures and atomicity --------------------------------------------------------------


def test_recompute_with_invalid_rules_file_keeps_old_state(
    db: SimpleDatabase, svc: EngineGameService, rules_file: Path
) -> None:
    _seed(db)
    assert svc.recompute().ok
    before = svc.character()
    rules_file.write_text("version: 1\nstats: []\n", encoding="utf-8")
    res = svc.recompute()
    assert not res.ok
    assert res.error == "rules are invalid: stats: must have at least 1 item(s)"
    assert res.days_computed == 0
    after = svc.character()
    assert after == before  # served from the stored snapshot of the rules that produced the tables


def test_recompute_with_missing_rules_file(db: SimpleDatabase, tmp_path: Path) -> None:
    svc = EngineGameService(db, tmp_path / "nope.yaml", "UTC", clock=fixed_clock(TODAY))
    res = svc.recompute()
    assert not res.ok and res.error is not None and "file not found" in res.error
    assert svc.character().stats == []  # no rules at all: an empty but valid character


def test_dbt_failure_is_reported(tmp_path: Path, rules_file: Path) -> None:
    db = SimpleDatabase(tmp_path / "empty.duckdb")  # no raw schema
    svc = EngineGameService(db, rules_file, "UTC", clock=fixed_clock(TODAY))
    res = svc.recompute()
    assert not res.ok
    assert res.error is not None and res.error.startswith("dbt failed")


def test_write_failure_rolls_back_to_previous_tables(
    db: SimpleDatabase, svc: EngineGameService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db)
    assert svc.recompute().ok
    before = (
        svc.character(),
        svc.history(TODAY - timedelta(days=5), TODAY),
        svc.quests(),
        svc.achievements(),
    )
    insert_events(db, [("s9", "steps", utc("2026-01-03T12:00:00+00:00"), None, 20000.0, "count")])

    real_insert = service_mod._insert

    def failing_insert(con: Any, table: str, rows: Any) -> None:
        real_insert(con, table, rows)
        if table == "game_quests_daily":  # after several tables were already rewritten
            raise RuntimeError("simulated crash mid-write")

    monkeypatch.setattr(service_mod, "_insert", failing_insert)
    res = svc.recompute()
    assert not res.ok and res.error is not None and "simulated crash" in res.error
    after = (svc.character(), svc.history(TODAY - timedelta(days=5), TODAY), svc.quests(), svc.achievements())
    assert after == before

    monkeypatch.setattr(service_mod, "_insert", real_insert)
    assert svc.recompute().ok
    assert svc.character().total_xp > before[0].total_xp


def test_snapshot_rules_are_used_until_next_recompute(
    db: SimpleDatabase, svc: EngineGameService, rules_file: Path, default_rules_text: str
) -> None:
    _seed(db)
    assert svc.recompute().ok
    rules_file.write_text(default_rules_text.replace("name: Strength", "name: Brawn"), encoding="utf-8")
    fresh = EngineGameService(db, rules_file, "Europe/Warsaw", clock=fixed_clock(TODAY))  # empty cache
    assert next(s for s in fresh.character().stats if s.id == "STR").name == "Strength"
    assert fresh.recompute().ok
    assert next(s for s in fresh.character().stats if s.id == "STR").name == "Brawn"


def test_concurrent_reads_during_recompute(db: SimpleDatabase, svc: EngineGameService) -> None:
    _seed(db)
    assert svc.recompute().ok
    errors: list[BaseException] = []
    stop = threading.Event()

    def reader() -> None:
        try:
            while not stop.is_set():
                ch = svc.character()
                assert len(ch.stats) == 5
                svc.quests()
                svc.history(TODAY - timedelta(days=5), TODAY)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=reader) for _ in range(3)]
    for t in threads:
        t.start()
    try:
        for _ in range(2):
            assert svc.recompute().ok
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=30)
    assert errors == []
