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
from statquest.engine.dbt_runner import DbtError
from statquest.engine.service import (
    EngineGameService,
    RulesApplyError,
    create_game_service,
    lock_held_by_current_thread,
)
from tests.engine.conftest import DEFAULT_RULES_PATH, fixed_clock, insert_events, utc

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
    assert bd.day == later and bd.explanation  # evaluated for that day, not the last computed one
    focus = next(s for s in ch.stats if s.id == "FOCUS")
    assert focus.modifiers == []  # today's same-day buffs are not active three days later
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


# --- fix round 1: rules save is serialised with its rebuild and reports failed application -----


def test_save_rules_reports_saved_but_not_applied(
    db: SimpleDatabase,
    svc: EngineGameService,
    rules_file: Path,
    default_rules_text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed(db)
    assert svc.recompute().ok
    assert svc.character().name == "Adventurer"

    def failing_run() -> Any:
        raise DbtError("dbt failed: boom")

    monkeypatch.setattr(svc._dbt, "run", failing_run)
    new_text = default_rules_text.replace("name: Adventurer", "name: Renamed")
    with pytest.raises(RuntimeError, match="rules saved but recompute failed: dbt failed: boom") as exc:
        svc.save_rules(new_text)
    assert isinstance(exc.value, RulesApplyError)
    assert not isinstance(exc.value, RulesValidationError)
    assert rules_file.read_text(encoding="utf-8") == new_text  # saved ...
    assert svc.character().name == "Adventurer"  # ... but not applied


def test_concurrent_saves_do_not_interleave(
    db: SimpleDatabase,
    svc: EngineGameService,
    rules_file: Path,
    default_rules_text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed(db)
    text_a = default_rules_text.replace("name: Adventurer", "name: Alpha")
    text_b = default_rules_text.replace("name: Adventurer", "name: Bravo")
    real_run = svc._dbt.run
    real_evaluate = service_mod.evaluate
    entered, release = threading.Event(), threading.Event()
    applied: list[str] = []

    def paused_run() -> Any:
        if not entered.is_set():  # pause save A inside its rebuild, after its file replacement
            entered.set()
            assert release.wait(10)
        return real_run()

    def recording_evaluate(rules: Any, *args: Any, **kwargs: Any) -> Any:
        applied.append(rules.character.name)
        return real_evaluate(rules, *args, **kwargs)

    monkeypatch.setattr(svc._dbt, "run", paused_run)
    monkeypatch.setattr(service_mod, "evaluate", recording_evaluate)
    errors: list[BaseException] = []

    def save(text: str) -> None:
        try:
            svc.save_rules(text)
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    a = threading.Thread(target=save, args=(text_a,))
    a.start()
    assert entered.wait(10)
    b = threading.Thread(target=save, args=(text_b,))
    b.start()
    b.join(0.3)
    assert b.is_alive()  # B waits for A's rebuild ...
    assert rules_file.read_text(encoding="utf-8") == text_a  # ... before replacing the file
    release.set()
    a.join(30)
    b.join(30)
    assert not a.is_alive() and not b.is_alive() and errors == []
    assert applied == ["Alpha", "Bravo"]  # each rebuild used its own save's rules
    assert rules_file.read_text(encoding="utf-8") == text_b
    assert svc.character().name == "Bravo"


# --- fix round 1: dbt never runs next to a live connection of the calling thread ---------------


def test_recompute_inside_an_open_connection_is_refused(
    db: SimpleDatabase, svc: EngineGameService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db)
    calls: list[str] = []
    monkeypatch.setattr(svc._dbt, "run", lambda: calls.append("dbt"))
    with db.connect() as con:
        res = svc.recompute()
        assert con.execute("SELECT 1").fetchone() == (1,)
    assert not res.ok and res.days_computed == 0
    assert res.error is not None and res.error.startswith("recompute refused")
    assert calls == []  # dbt did not run


def test_save_rules_inside_an_open_connection_writes_nothing(
    db: SimpleDatabase, svc: EngineGameService, rules_file: Path, default_rules_text: str
) -> None:
    with db.connect(), pytest.raises(RuntimeError, match="rules not saved") as exc:
        svc.save_rules(default_rules_text.replace("name: Adventurer", "name: Nested"))
    assert not isinstance(exc.value, RulesValidationError)
    assert rules_file.read_text(encoding="utf-8") == default_rules_text


def test_recompute_from_another_thread_waits_for_the_lock(db: SimpleDatabase, svc: EngineGameService) -> None:
    _seed(db)
    results: list[schemas.RecomputeResult] = []
    with db.connect():
        t = threading.Thread(target=lambda: results.append(svc.recompute()))
        t.start()
        t.join(0.2)
        assert t.is_alive()  # another thread's connection: wait, don't refuse
    t.join(30)
    assert results and results[0].ok


def test_lock_held_by_current_thread() -> None:
    lock = threading.RLock()
    assert not lock_held_by_current_thread(lock)
    with lock:
        assert lock_held_by_current_thread(lock)
        seen: list[bool] = []
        other = threading.Thread(target=lambda: seen.append(lock_held_by_current_thread(lock)))
        other.start()
        other.join()
        assert seen == [False]
    assert not lock_held_by_current_thread(lock)


def test_lock_held_by_current_thread_fallback_uses_repr() -> None:
    class ReprOnlyLock:  # no `_is_owned`: the owner id is read from the repr
        def __init__(self, owner: int | None) -> None:
            self.owner = owner

        def __repr__(self) -> str:
            if self.owner is None:
                return "<unlocked _thread.RLock object owner=0 count=0 at 0x1>"
            return f"<locked _thread.RLock object owner={self.owner} count=1 at 0x1>"

    assert lock_held_by_current_thread(ReprOnlyLock(threading.get_ident()))
    assert not lock_held_by_current_thread(ReprOnlyLock(threading.get_ident() + 1))
    assert not lock_held_by_current_thread(ReprOnlyLock(None))
    assert not lock_held_by_current_thread(object())


# --- fix round 1: day-specific reads follow §7.1 for any day -----------------------------------


def test_day_after_last_computed_day_continues_streaks(db: SimpleDatabase, svc: EngineGameService) -> None:
    _seed(db)  # Jan 3 (today): slept 8h -> well_rested holds; Jan 2: 5h -> it did not
    assert svc.recompute().ok
    streak = {s.id: s for s in svc.character().streaks}["well_rested"]
    assert (streak.current, streak.best, streak.active_today) == (0, 1, True)
    nxt = {s.id: s for s in svc.character(TODAY + timedelta(days=1)).streaks}["well_rested"]
    assert (nxt.current, nxt.best, nxt.active_today) == (1, 1, False)  # yesterday's run counts


def test_future_day_buffs_and_modifiers_agree(db: SimpleDatabase, svc: EngineGameService) -> None:
    _seed(db)
    assert svc.recompute().ok
    for d in (TODAY, TODAY + timedelta(days=1), TODAY + timedelta(days=5)):
        ch = svc.character(d)
        active = {b.id for b in ch.active_buffs}
        assert active == {b.id for b in svc.buffs(d)}
        for s in ch.stats:
            assert {m.buff_id for m in s.modifiers} <= active, (d, s.id)
            assert {m.buff_id for m in svc.stat_breakdown(s.id, d).modifiers} == {
                m.buff_id for m in s.modifiers
            }
    assert svc.character(TODAY + timedelta(days=1)).active_buffs == []


def test_title_on_a_day_before_tracking_uses_first_match(
    db: SimpleDatabase, tmp_path: Path, default_rules_text: str
) -> None:
    _seed(db)
    import yaml

    data = yaml.safe_load(default_rules_text)
    data["character"]["titles"] = [{"min_level": 3, "title": "Veteran only"}]
    path = tmp_path / "custom.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    svc = EngineGameService(db, path, "Europe/Warsaw", clock=fixed_clock(TODAY))
    assert svc.recompute().ok
    early = svc.character(TODAY - timedelta(days=30))
    assert (early.level, early.title) == (1, "Novice")
    assert all(s.value == 0 for s in early.stats) and early.active_buffs == []


def test_incomplete_today_is_reevaluated_after_midnight(db: SimpleDatabase, rules_file: Path) -> None:
    _seed(db)
    insert_events(db, [("s2", "steps", utc("2026-01-03T09:00:00+00:00"), None, 5000.0, "count")])
    now = {"day": TODAY}
    svc = EngineGameService(db, rules_file, "Europe/Warsaw", clock=lambda: now["day"])
    assert svc.recompute().ok
    # Jan 3 is today: steps arrived, the workout (missing: zero) has no data yet -> ignored
    as_today = svc.stat_breakdown("STR", TODAY)
    workout = next(i for i in as_today.inputs if i.metric == "workout")
    assert workout.contribution == 0 and workout.note == "no data yet today, ignored"
    assert as_today.daily_score == pytest.approx(50.0)  # 5,000 / 10,000 steps, renormalised
    # after midnight (no recompute yet), Jan 3 is a past day and uses `missing: zero`
    now["day"] = TODAY + timedelta(days=1)
    as_past = svc.stat_breakdown("STR", TODAY)
    workout = next(i for i in as_past.inputs if i.metric == "workout")
    assert workout.note == "no data, counts as 0"
    assert as_past.daily_score == pytest.approx(30.0)  # 0.6 x 50%
    # a recompute stores the same result
    assert svc.recompute().ok
    assert svc.stat_breakdown("STR", TODAY) == as_past


# --- fix round 1: buff kinds in history (decision 0006) ----------------------------------------


def test_history_reports_buff_kinds(db: SimpleDatabase, svc: EngineGameService) -> None:
    _seed(db)
    assert svc.recompute().ok
    hist = svc.history(TODAY - timedelta(days=1), TODAY)
    assert hist[0].buffs == ["sleep_deprived"]
    assert hist[0].buff_kinds == {"sleep_deprived": "debuff"}
    assert set(hist[1].buff_kinds) == set(hist[1].buffs)
    assert hist[1].buff_kinds["well_rested"] == "buff"
    assert hist[1].buff_kinds["stuffy_air"] == "debuff"


def test_default_rules_file_is_the_tested_one() -> None:
    assert "id: momentum" in DEFAULT_RULES_PATH.read_text(encoding="utf-8")


# --- fix round 2: one generation per read, consistent day reads (Codex round-2 review) ---------


def _momentum(svc: EngineGameService, day: date) -> bool:
    return "momentum" in {b.id for b in svc.buffs(day)}


@pytest.mark.parametrize("rebuild_fails", [True, False])
def test_paused_reader_never_publishes_an_old_generation(
    db: SimpleDatabase,
    svc: EngineGameService,
    rules_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    rebuild_fails: bool,
) -> None:
    # finding 2: a read for tomorrow's buffs pauses after copying the generation's metrics; meanwhile
    # a 35-minute workout arrives, dbt commits new metrics and the game-table write fails (or succeeds)
    _seed(db)
    assert svc.recompute().ok
    tomorrow = TODAY + timedelta(days=1)

    real_evaluate = service_mod.evaluate
    reader_ident: list[int] = []
    paused, go = threading.Event(), threading.Event()

    def pausing_evaluate(*args: Any, **kwargs: Any) -> Any:
        if reader_ident and threading.get_ident() == reader_ident[0] and not go.is_set():
            paused.set()
            assert go.wait(30)
        return real_evaluate(*args, **kwargs)

    monkeypatch.setattr(service_mod, "evaluate", pausing_evaluate)
    paused_result: list[bool] = []

    def reader() -> None:
        reader_ident.append(threading.get_ident())
        paused_result.append(_momentum(svc, tomorrow))

    t = threading.Thread(target=reader)
    t.start()
    assert paused.wait(30)  # the reader holds the old generation's metrics, outside the lock

    insert_events(
        db,
        [
            (
                "w1",
                "workout",
                utc("2026-01-03T09:00:00+00:00"),
                utc("2026-01-03T09:35:00+00:00"),
                35.0,
                "minutes",
            )
        ],
    )
    real_insert = service_mod._insert
    if rebuild_fails:

        def failing_insert(con: Any, table: str, rows: Any) -> None:
            if table == "game_quests_daily":
                raise RuntimeError("simulated game-table write failure")
            real_insert(con, table, rows)

        monkeypatch.setattr(service_mod, "_insert", failing_insert)
    assert svc.recompute().ok is not rebuild_fails
    with db.connect() as con:  # dbt did build the new metrics either way
        assert con.execute("SELECT count(*) FROM daily_metrics WHERE kind = 'workout'").fetchone() == (1,)

    go.set()
    t.join(30)
    assert paused_result == [False]  # the paused read answers from the generation it started on
    assert svc._eval_cache == {}  # ... but never publishes it after the invalidation

    fresh = EngineGameService(db, rules_file, "Europe/Warsaw", clock=fixed_clock(TODAY))
    # failed rebuild: the last successful generation (no workout) everywhere; success: the new one
    assert _momentum(svc, tomorrow) is _momentum(fresh, tomorrow) is not rebuild_fails
    assert svc.character(tomorrow) == fresh.character(tomorrow)
    assert svc.stat_breakdown("STR", tomorrow) == fresh.stat_breakdown("STR", tomorrow)

    monkeypatch.setattr(service_mod, "_insert", real_insert)
    assert svc.recompute().ok
    assert _momentum(svc, tomorrow) and _momentum(fresh, tomorrow)


def test_failed_rebuild_keeps_fallback_reads_on_the_last_good_generation(
    db: SimpleDatabase, svc: EngineGameService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db)
    assert svc.recompute().ok
    later = TODAY + timedelta(days=2)
    before = (svc.character(later), svc.buffs(later), svc.quests(later))
    insert_events(db, [("s9", "steps", utc("2026-01-03T12:00:00+00:00"), None, 20000.0, "count")])

    def failing_write(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("simulated game-table write failure")

    monkeypatch.setattr(svc, "_write", failing_write)
    assert not svc.recompute().ok
    # daily_metrics already has the new steps, but the game tables and the fallback do not mix them in
    assert (svc.character(later), svc.buffs(later), svc.quests(later)) == before
    assert svc.character().total_xp == before[0].total_xp


def _one_day_str_rules(tmp_path: Path, **extra: Any) -> Path:
    import yaml

    from tests.engine.conftest import rules_dict

    data = rules_dict(
        stats=[
            {
                "id": "STR",
                "name": "Strength",
                "window_days": 1,
                "inputs": [
                    {"metric": "steps", "target": 10000, "weight": 1},
                    {"metric": "workout", "target": 30, "weight": 1},
                ],
            }
        ],
        **extra,
    )
    path = tmp_path / "one_day.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _str(ch: schemas.Character) -> float:
    return next(s.value for s in ch.stats if s.id == "STR")


def test_history_and_day_reads_agree_after_midnight(db: SimpleDatabase, tmp_path: Path) -> None:
    # finding 3: today's one-day STR with steps present and the workout still missing
    insert_events(db, [("s1", "steps", utc("2026-01-03T09:00:00+00:00"), None, 10000.0, "count")])
    now = {"day": TODAY}
    svc = EngineGameService(db, _one_day_str_rules(tmp_path), "UTC", clock=lambda: now["day"])
    assert svc.recompute().ok
    assert _str(svc.character(TODAY)) == 100.0  # incomplete day: the workout is ignored
    assert svc.history(TODAY, TODAY)[0].stats["STR"] == 100.0

    now["day"] = TODAY + timedelta(days=1)  # midnight, no recompute yet
    assert _str(svc.character(TODAY)) == 50.0  # a past day: the missing workout counts as 0
    hist = svc.history(TODAY - timedelta(days=3), TODAY + timedelta(days=1))
    by_day = {h.day: h for h in hist}
    assert by_day[TODAY].stats["STR"] == 50.0  # was 100 from the stale row
    assert svc.stat_breakdown("STR", TODAY).value == 50.0
    for d, h in by_day.items():
        ch = svc.character(d)
        assert (h.level, h.total_xp, h.xp_gained, h.stats) == (
            ch.level,
            ch.total_xp,
            ch.xp_today,
            {s.id: s.value for s in ch.stats},
        )
        assert h.buffs == [b.id for b in svc.buffs(d)]
    # the new today has no data: a one-day window shows yesterday's value
    assert _str(svc.character(now["day"])) == 50.0
    stale = (hist, svc.achievements(), svc.character(TODAY), svc.quests(TODAY))
    assert svc.recompute().ok  # a recompute stores exactly what was served
    hist2 = svc.history(TODAY - timedelta(days=3), TODAY + timedelta(days=1))
    assert (hist2, svc.achievements(), svc.character(TODAY), svc.quests(TODAY)) == stale


def test_xp_from_late_streak_achievements_is_not_dropped(db: SimpleDatabase, tmp_path: Path) -> None:
    # finding 3: a streak with `missing: true` and a 450-day achievement worth 1,000 XP
    insert_events(db, [("s1", "steps", utc("2026-01-03T09:00:00+00:00"), None, 10000.0, "count")])
    path = _one_day_str_rules(
        tmp_path,
        streaks=[
            {
                "id": "idle",
                "name": "Idle",
                "when": {"metric": "steps", "op": ">=", "value": 1, "missing": True},
            }
        ],
        achievements=[
            {"id": "s450", "title": "S450", "xp": 1000, "criterion": {"streak": {"id": "idle", "gte": 450}}}
        ],
    )
    svc = EngineGameService(db, path, "UTC", clock=fixed_clock(TODAY))
    assert svc.recompute().ok
    assert svc.character(TODAY + timedelta(days=448)).total_xp == 0
    day500 = svc.character(TODAY + timedelta(days=500))
    assert day500.total_xp == 1000  # unlocked on day 449 (TODAY counts as the first day)
    assert day500.level == 7  # 100+115+132+152+175+201 = 875 <= 1000 < 875 + 231
    assert {s.id: s.current for s in day500.streaks} == {"idle": 500}
    far = svc.character(date(9999, 12, 31))  # exact and fast, however far
    assert far.total_xp == 1000 and far.as_of == date(9999, 12, 31)


def test_lock_fallback_fails_closed_when_the_owner_is_unknown() -> None:
    # Codex minor: a lock that says it is locked but not by whom must not let dbt run
    class OpaqueLock:
        def __init__(self, locked: bool) -> None:
            self.locked = locked

        def __repr__(self) -> str:
            return f"<{'locked' if self.locked else 'unlocked'} somelib.Lock object at 0x1>"

    assert lock_held_by_current_thread(OpaqueLock(True))
    assert not lock_held_by_current_thread(OpaqueLock(False))
