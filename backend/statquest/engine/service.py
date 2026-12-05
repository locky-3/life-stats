"""Engine entry point: the `GameService` implementation (CONTRACTS.md §6).

`recompute()` runs dbt (raw_events -> daily_metrics), evaluates the rules in Python and replaces
every `game_*` table in a single DuckDB transaction, so readers see either the old or the new
state and never a half-written one. Every read method is served from those tables plus a
snapshot of the rules that produced them (stored in `game_meta`).

A *generation* is one successful recompute: its rules (`game_meta`), its result rows and the exact
daily metrics it evaluated (`game_daily_metrics`, a copy written in the same transaction). Days the
stored rows can't answer (after the last computed day, or every day once the clock passed the
recompute's "today") are evaluated on the fly from that same generation only, never from a
`daily_metrics` table that a later, failed rebuild may already have replaced. On-the-fly results are
cached per generation, and a read that started before an invalidation never publishes its result.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import duckdb

from statquest.api import schemas
from statquest.contracts import Database, GameService, RulesValidationError
from statquest.engine.dbt_runner import DbtError, DbtRunner, validate_timezone
from statquest.engine.evaluator import (
    DEFAULT_TITLE,
    MAX_FUTURE_DAYS,
    DayResult,
    Evaluation,
    InputResult,
    MetricDay,
    Metrics,
    StatDayResult,
    evaluate,
    title_for,
    xp_to_next_level,
)
from statquest.engine.fmt import unit_for
from statquest.engine.rules import WEEKDAYS, BuffRule, Rules, StatRule, parse_rules, validate_rules_text

log = logging.getLogger(__name__)

Clock = Callable[[], date]

# Engine-owned tables (CONTRACTS.md §3.3). Table names are constants, never user input.
_TABLES: dict[str, str] = {
    "game_meta": "key VARCHAR PRIMARY KEY, value VARCHAR",
    # the daily metrics this generation evaluated (filled from `daily_metrics` in the write transaction)
    "game_daily_metrics": (
        'day DATE, kind VARCHAR, unit VARCHAR, "sum" DOUBLE, "avg" DOUBLE, "min" DOUBLE, "max" DOUBLE, '
        '"count" BIGINT'
    ),
    "game_character_daily": (
        "day DATE PRIMARY KEY, level INTEGER, total_xp BIGINT, xp_gained BIGINT, "
        "xp_into_level BIGINT, xp_for_next_level BIGINT, title VARCHAR"
    ),
    "game_stat_daily": (
        "day DATE, stat_id VARCHAR, value DOUBLE, base_value DOUBLE, daily_score DOUBLE, "
        "level INTEGER, xp BIGINT, xp_into_level BIGINT, xp_for_next_level BIGINT, delta_7d DOUBLE, "
        "detail JSON, PRIMARY KEY (day, stat_id)"
    ),
    "game_buffs_daily": (
        "day DATE, buff_id VARCHAR, kind VARCHAR, reason VARCHAR, effects JSON, PRIMARY KEY (day, buff_id)"
    ),
    "game_quests_daily": (
        "day DATE, quest_id VARCHAR, progress DOUBLE, unit VARCHAR, has_data BOOLEAN, completed BOOLEAN, "
        "xp_reward INTEGER, PRIMARY KEY (day, quest_id)"
    ),
    "game_streaks_daily": (
        "day DATE, streak_id VARCHAR, current INTEGER, best INTEGER, active_today BOOLEAN, "
        "PRIMARY KEY (day, streak_id)"
    ),
    "game_xp_ledger": "day DATE, source_type VARCHAR, source_id VARCHAR, stat_id VARCHAR, xp BIGINT",
    "game_achievements": "achievement_id VARCHAR PRIMARY KEY, unlocked_on DATE, progress DOUBLE",
}
_INSERT_CHUNK = 400


def create_game_service(
    db: Database,
    rules_path: Path,
    timezone: str,
    character_name: str | None = None,
) -> GameService:
    """Build the engine's GameService implementation (CONTRACTS.md §6)."""
    return EngineGameService(db, rules_path, timezone, character_name)


class RulesApplyError(RuntimeError):
    """The rules file was saved, but applying it (recompute) failed.

    Deliberately not a `RulesValidationError`: the text was valid and is now on disk, so callers
    can tell "saved" from "applied" (core maps unexpected errors to HTTP 500).
    """


def lock_held_by_current_thread(lock: Any) -> bool:
    """True when the calling thread already owns `lock` (an `RLock`).

    Uses `RLock._is_owned()` (CPython's C and Python RLock both provide it; it is what
    `threading.Condition` relies on). Fallback: parse the owner thread id from `repr(lock)`
    (`<locked _thread.RLock object owner=123 count=1 ...>`). A lock that reports itself locked
    without saying by whom fails closed (True: the caller refuses to run dbt rather than risk it
    next to its own open connection); an unlocked one, or an object that is no lock, gives False.
    """
    is_owned = getattr(lock, "_is_owned", None)
    if callable(is_owned):
        with contextlib.suppress(Exception):
            return bool(is_owned())
    text = repr(lock)
    match = re.search(r"owner=(\d+)", text)
    if match is not None:
        return int(match.group(1)) == threading.get_ident()
    return text.startswith("<locked")


@dataclass(slots=True)
class _DayView:
    """Everything the day-specific reads need for one day, from stored rows or a fresh evaluation."""

    level: int
    total_xp: int
    xp_gained: int
    xp_into_level: int
    xp_for_next_level: int
    title: str
    stats: dict[str, _StatRow]
    buffs: dict[str, str]  # buff id -> reason
    quests: dict[str, tuple[float, str, bool]]  # quest id -> (progress, unit, completed)
    streaks: dict[str, tuple[int, int, bool]]  # streak id -> (current, best, active_today)


@dataclass(frozen=True, slots=True)
class _Evaluate:
    """An on-the-fly evaluation of one generation, done after the connection is closed.

    `through` is None for the natural range (first day with data .. max(today, last data day)), which
    is what a recompute now would store; otherwise the range is extended to that day.
    """

    key: tuple[Any, ...]
    metrics: Metrics
    today: date
    through: date | None
    epoch: int


class EngineGameService:
    """`GameService` backed by dbt + the Python rules evaluator. Thread-safe via `db.lock`."""

    def __init__(
        self,
        db: Database,
        rules_path: Path,
        timezone: str,
        character_name: str | None = None,
        *,
        clock: Clock | None = None,
        dbt_project_dir: Path | None = None,
    ) -> None:
        self._db = db
        self._rules_path = Path(rules_path)
        self._tz = ZoneInfo(validate_timezone(timezone))
        self._character_name = character_name or None
        self._clock: Clock = clock or (lambda: datetime.now(self._tz).date())
        kwargs: dict[str, Any] = {} if dbt_project_dir is None else {"project_dir": dbt_project_dir}
        self._dbt = DbtRunner(Path(db.path), timezone, **kwargs)
        self._rules_cache: dict[str, Rules] = {}
        self._eval_cache: dict[tuple[Any, ...], Evaluation] = {}
        self._cache_lock = threading.Lock()
        self._epoch = 0
        """Bumped (with the caches cleared) whenever a recompute ends, successful or not. A read that
        planned under an older epoch may still answer its own request, but never fills the cache."""

    # ------------------------------------------------------------------ recompute

    def recompute(self) -> schemas.RecomputeResult:
        started = datetime.now(UTC)
        if lock_held_by_current_thread(self._db.lock):
            # The lock is reentrant: a caller inside `with db.connect():` would let dbt open the
            # file while that connection is still live, which DuckDB does not allow (§1).
            return _failed(started, NESTED_RECOMPUTE_ERROR)
        with self._db.lock:
            return self._recompute_locked(started)

    def _recompute_locked(self, started: datetime, text: str | None = None) -> schemas.RecomputeResult:
        """Caller holds `db.lock` and no connection. `text` = rules to apply (default: the file)."""
        days = 0
        error: str | None = None
        try:
            if text is None:
                text = self._rules_text_for_recompute()
            rules = parse_rules(text)
            self._dbt.run()  # no DuckDB connection is open: we hold the lock and checked nesting
            with self._db.connect() as con:
                metrics = _read_metrics(con)
            today = self._clock()
            evaluation = evaluate(rules, metrics, today)
            with self._db.connect() as con:
                self._write(con, text, rules, evaluation, started, today)
            days = len(evaluation.days)
            self._remember_rules(text, rules)
        except RulesValidationError as exc:
            error = "rules are invalid: " + "; ".join(exc.errors[:10])
        except DbtError as exc:
            error = str(exc)
        except Exception as exc:
            log.exception("recompute failed")
            error = f"recompute failed: {type(exc).__name__}: {_clip(str(exc))}"
        finally:
            with self._cache_lock:
                self._epoch += 1
                self._eval_cache.clear()
        if error:
            log.warning("recompute failed: %s", error)
            return _failed(started, error)
        return schemas.RecomputeResult(
            started_at=started, finished_at=datetime.now(UTC), days_computed=days, ok=True, error=None
        )

    def _write(
        self,
        con: duckdb.DuckDBPyConnection,
        rules_text: str,
        rules: Rules,
        ev: Evaluation,
        at: datetime,
        today: date,
    ) -> None:
        rows = _rows(ev, {b.id: b.kind for b in rules.buffs})
        meta = [
            ("generation", uuid.uuid4().hex),
            ("rules_hash", _hash(rules_text)),
            ("rules_text", rules_text),
            ("computed_at", at.isoformat()),
            ("today", today.isoformat()),
            ("first_day", ev.days[0].day.isoformat() if ev.days else ""),
            ("last_day", ev.days[-1].day.isoformat() if ev.days else ""),
        ]
        con.execute("BEGIN TRANSACTION")
        try:
            for table, ddl in _TABLES.items():
                con.execute(f"CREATE OR REPLACE TABLE {table} ({ddl})")
            _insert(con, "game_meta", meta)
            # The same rows `_read_metrics` returned: dbt only runs under `db.lock`, which we hold.
            con.execute(
                'INSERT INTO game_daily_metrics SELECT day, kind, unit, "sum", "avg", "min", "max", "count" '
                "FROM daily_metrics"
            )
            for table, table_rows in rows.items():
                _insert(con, table, table_rows)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ rules

    def rules_text(self) -> str:
        try:
            return self._read_rules_file()
        except FileNotFoundError:
            return ""

    def validate_rules(self, text: str) -> list[str]:
        return validate_rules_text(text)

    def save_rules(self, text: str) -> None:
        """Validate, atomically replace the file, then recompute with exactly this text.

        Replacement and rebuild run under `db.lock`, so concurrent saves can't interleave (each
        save's rebuild applies its own rules). Raises `RulesValidationError` when invalid (nothing
        written), `RulesApplyError` when the file was saved but the recompute failed, and
        `RuntimeError` (nothing written) when called while this thread holds the database lock.
        """
        errors = validate_rules_text(text)
        if errors:
            raise RulesValidationError(errors)
        if lock_held_by_current_thread(self._db.lock):
            raise RuntimeError(f"rules not saved: {NESTED_RECOMPUTE_ERROR}")
        with self._db.lock:
            _atomic_write(self._rules_path, text)
            result = self._recompute_locked(datetime.now(UTC), text)
        if not result.ok:
            raise RulesApplyError(f"rules saved but recompute failed: {result.error}")

    def _read_rules_file(self) -> str:
        return self._rules_path.read_text(encoding="utf-8")

    def _rules_text_for_recompute(self) -> str:
        try:
            return self._read_rules_file()
        except FileNotFoundError:
            raise RulesValidationError([f"rules: file not found: {self._rules_path}"]) from None
        except UnicodeDecodeError:
            raise RulesValidationError(["rules: file is not valid UTF-8"]) from None

    def _remember_rules(self, text: str, rules: Rules) -> None:
        with self._cache_lock:
            if len(self._rules_cache) > 8:
                self._rules_cache.clear()
            self._rules_cache[_hash(text)] = rules

    def _snapshot(self, con: duckdb.DuckDBPyConnection) -> Rules | None:
        """Rules that produced the current game tables; falls back to the rules file."""
        row = _fetchone(con, "SELECT value FROM game_meta WHERE key = 'rules_hash'")
        if row is not None:
            with self._cache_lock:
                cached = self._rules_cache.get(row[0])
            if cached is not None:
                return cached
            text_row = _fetchone(con, "SELECT value FROM game_meta WHERE key = 'rules_text'")
            if text_row is not None:
                with contextlib.suppress(RulesValidationError):
                    rules = parse_rules(text_row[0])
                    self._remember_rules(text_row[0], rules)
                    return rules
        try:
            text = self._read_rules_file()
            rules = parse_rules(text)
        except (OSError, RulesValidationError):
            return None
        self._remember_rules(text, rules)
        return rules

    # ------------------------------------------------------------------ day views

    def _today(self) -> date:
        return self._clock()

    def _stale(self, meta: Mapping[str, str], today: date) -> bool:
        """True when the stored rows no longer match what a recompute would store now: the clock
        moved past the recompute's "today", whose rows used the incomplete-day semantics."""
        return _parse_day(meta.get("today")) != today

    def _natural_plan(
        self,
        con: duckdb.DuckDBPyConnection,
        meta: Mapping[str, str],
        today: date,
        through: date | None = None,
    ) -> Evaluation | _Evaluate:
        """This generation evaluated with the clock's `today` (cached, or a plan to evaluate)."""
        key = (_generation(meta), today, through)
        with self._cache_lock:
            cached = self._eval_cache.get(key)
            epoch = self._epoch
        if cached is not None:
            return cached
        return _Evaluate(key, _read_metrics_or_empty(con, "game_daily_metrics"), today, through, epoch)

    def _run(self, rules: Rules, plan: Evaluation | _Evaluate) -> Evaluation:
        """Evaluate a plan (outside the database lock) and cache it if no recompute ended meanwhile."""
        if isinstance(plan, Evaluation):
            return plan
        ev = evaluate(rules, plan.metrics, plan.today, plan.through)
        with self._cache_lock:
            if self._epoch == plan.epoch:  # otherwise this generation is gone: don't publish it
                if len(self._eval_cache) >= 4:
                    self._eval_cache.clear()
                self._eval_cache[plan.key] = ev
        return ev

    def _plan_day(
        self, con: duckdb.DuckDBPyConnection, rules: Rules, day: date
    ) -> _DayView | tuple[Evaluation | _Evaluate, date]:
        """The requested day with §7.1 semantics, whether or not the last recompute stored it.

        * Stored rows answer when the clock's today equals the recompute's today and the day was
          computed. `history()` uses the same rule, so both always agree.
        * Days before tracking started (§7.1 item 8) are the zero state: level 1, no XP, stats 0,
          no buffs, streaks 0, title by the usual first match (`top_stat` never matches at 0).
        * Otherwise the generation is evaluated on the fly with the clock's today (exactly what a
          recompute now would store), extended to the day if it is after the natural range.
        """
        meta = _meta(con)
        first = _parse_day(meta.get("first_day"))
        last = _parse_day(meta.get("last_day"))
        today = self._today()
        if first is not None and day < first:
            return _zero_view(rules)
        if not self._stale(meta, today) and first is not None and last is not None and first <= day <= last:
            view = _stored_view(con, day)
            if view is not None:
                return view
        natural_end = _natural_end(con, today)
        through = None if day <= natural_end else day
        return self._natural_plan(con, meta, today, through), day

    def _read_day(self, day: date) -> tuple[Rules | None, _DayView | None]:
        with self._db.connect() as con:
            rules = self._snapshot(con)
            plan = self._plan_day(con, rules, day) if rules else None
        if rules is None or plan is None:
            return rules, None
        if isinstance(plan, _DayView):
            return rules, plan
        ev = self._run(rules, plan[0])
        result = next((r for r in reversed(ev.days) if r.day == day), None)
        return rules, _zero_view(rules) if result is None else _view_from_result(rules, result)

    # ------------------------------------------------------------------ reads

    def character(self, day: date | None = None) -> schemas.Character:
        day = day or self._today()
        rules, view = self._read_day(day)
        if rules is None or view is None:
            return schemas.Character(
                name=self._character_name or "Adventurer",
                title=DEFAULT_TITLE,
                level=1,
                total_xp=0,
                xp_into_level=0,
                xp_for_next_level=xp_to_next_level(1, 100, 1.15),
                xp_today=0,
                stats=[],
                active_buffs=[],
                streaks=[],
                as_of=day,
            )
        streaks = []
        for sk in rules.streaks:
            current, best, active = view.streaks.get(sk.id, (0, 0, False))
            streaks.append(
                schemas.Streak(id=sk.id, name=sk.name, current=current, best=best, active_today=active)
            )
        return schemas.Character(
            name=self._character_name or rules.character.name,
            title=view.title,
            level=view.level,
            total_xp=view.total_xp,
            xp_into_level=view.xp_into_level,
            xp_for_next_level=view.xp_for_next_level,
            xp_today=view.xp_gained,
            stats=[_stat_value(rules, s, view.stats.get(s.id)) for s in rules.stats],
            active_buffs=_buff_list(rules, view, day),
            streaks=streaks,
            as_of=day,
        )

    def stat_breakdown(self, stat_id: str, day: date | None = None) -> schemas.StatBreakdown:
        day = day or self._today()
        rules, view = self._read_day(day)
        if rules is None or view is None:
            raise KeyError(stat_id)
        stat = rules.stat(stat_id)  # KeyError for unknown stats
        row = view.stats.get(stat_id)
        total_weight = sum(i.weight for i in stat.inputs)
        if row is None:
            inputs = [
                schemas.StatInput(
                    metric=i.metric,
                    field=i.field,
                    raw_value=None,
                    unit=unit_for(i.metric),
                    target=i.target,
                    weight=round(i.weight / total_weight, 4),
                    score=0.0,
                    contribution=0.0,
                    note="no data",
                )
                for i in stat.inputs
            ]
            return schemas.StatBreakdown(
                stat_id=stat.id,
                name=stat.name,
                day=day,
                value=0.0,
                base_value=0.0,
                daily_score=0.0,
                window_days=stat.window_days,
                inputs=inputs,
                modifiers=[],
                explanation=[
                    f"No data for {stat.id} yet: connect a data source or add a manual entry, then recompute"
                ],
            )
        detail = row.detail
        return schemas.StatBreakdown(
            stat_id=stat.id,
            name=stat.name,
            day=day,
            value=row.value,
            base_value=row.base_value,
            daily_score=row.daily_score or 0.0,
            window_days=int(detail.get("window_days", stat.window_days)),
            inputs=[schemas.StatInput.model_validate(i) for i in detail.get("inputs", [])],
            modifiers=[_modifier(m) for m in detail.get("modifiers", [])],
            explanation=list(detail.get("explanation", [])),
        )

    def history(self, start: date, end: date) -> list[schemas.HistoryDay]:
        """Stored rows, or (after midnight, before the next recompute) the same on-the-fly evaluation
        that single-day reads use, so `/history` and `character(day)` always agree."""
        with self._db.connect() as con:
            meta = _meta(con)
            today = self._today()
            rules = self._snapshot(con) if meta and self._stale(meta, today) else None
            if rules is not None:
                plan = self._natural_plan(con, meta, today)
            else:
                return _stored_history(con, start, end)
        ev = self._run(rules, plan)
        kinds = {b.id: b.kind for b in rules.buffs}
        return [_history_day(r, kinds) for r in ev.days if start <= r.day <= end]

    def daily_metrics(
        self, start: date, end: date, kinds: list[str] | None = None
    ) -> list[schemas.DailyMetric]:
        sql = (
            'SELECT day, kind, unit, "sum", "avg", "min", "max", "count" FROM daily_metrics '
            "WHERE day BETWEEN ? AND ?"
        )
        params: list[Any] = [start, end]
        if kinds:
            sql += " AND list_contains(?, kind)"
            params.append(list(kinds))
        sql += " ORDER BY day, kind"
        with self._db.connect() as con:
            rows = _fetchall(con, sql, params)
        return [
            schemas.DailyMetric(
                day=r[0],
                kind=r[1],
                unit=r[2],
                sum=float(r[3]),
                avg=float(r[4]),
                min=float(r[5]),
                max=float(r[6]),
                count=int(r[7]),
            )
            for r in rows
        ]

    def quests(self, day: date | None = None) -> list[schemas.Quest]:
        day = day or self._today()
        rules, view = self._read_day(day)
        if rules is None or view is None:
            return []
        weekday = WEEKDAYS[day.weekday()]
        out: list[schemas.Quest] = []
        for q in rules.quests:
            if weekday not in q.weekdays:
                continue
            progress, unit, completed = view.quests.get(q.id, (0.0, "", False))
            out.append(
                schemas.Quest(
                    id=q.id,
                    title=q.title,
                    description=q.description,
                    stat=q.stat,
                    day=day,
                    metric=q.metric,
                    target=q.target,
                    progress=progress,
                    unit=unit or unit_for(q.metric),
                    completed=completed,
                    xp_reward=q.xp,
                )
            )
        return out

    def achievements(self) -> list[schemas.Achievement]:
        plan: Evaluation | _Evaluate | None = None
        with self._db.connect() as con:
            rules = self._snapshot(con)
            meta = _meta(con)
            today = self._today()
            if rules is not None and meta and self._stale(meta, today):
                plan = self._natural_plan(con, meta, today)  # agree with the on-the-fly day reads
                rows: list[Any] = []
            else:
                rows = _fetchall(con, "SELECT achievement_id, unlocked_on, progress FROM game_achievements")
        if rules is None:
            return []
        if plan is not None:
            ev = self._run(rules, plan)
            rows = [(a.achievement_id, a.unlocked_on, round(a.progress, 4)) for a in ev.achievements.values()]
        by_id = {r[0]: r for r in rows}
        out: list[schemas.Achievement] = []
        for a in rules.achievements:
            r = by_id.get(a.id)
            unlocked_on: date | None = r[1] if r else None
            out.append(
                schemas.Achievement(
                    id=a.id,
                    title=a.title,
                    description=a.description,
                    icon=a.icon,
                    unlocked=unlocked_on is not None,
                    unlocked_on=unlocked_on,
                    progress=float(r[2]) if r else 0.0,
                )
            )
        return out

    def buffs(self, day: date | None = None) -> list[schemas.Buff]:
        day = day or self._today()
        rules, view = self._read_day(day)
        return _buff_list(rules, view, day) if rules and view else []


NESTED_RECOMPUTE_ERROR = (
    "recompute refused: the calling thread already holds the database lock (an open connection?); "
    "dbt must run with no other DuckDB connection open, so call it outside `with db.connect()`"
)


def _failed(started: datetime, error: str) -> schemas.RecomputeResult:
    return schemas.RecomputeResult(
        started_at=started, finished_at=datetime.now(UTC), days_computed=0, ok=False, error=error
    )


def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _stored_view(con: duckdb.DuckDBPyConnection, day: date) -> _DayView | None:
    row = _fetchone(
        con,
        "SELECT level, total_xp, xp_gained, xp_into_level, xp_for_next_level, title "
        "FROM game_character_daily WHERE day = ?",
        [day],
    )
    if row is None:
        return None
    buffs = _fetchall(con, "SELECT buff_id, reason FROM game_buffs_daily WHERE day = ?", [day])
    quests = _fetchall(
        con, "SELECT quest_id, progress, unit, completed FROM game_quests_daily WHERE day = ?", [day]
    )
    streaks = _fetchall(
        con, "SELECT streak_id, current, best, active_today FROM game_streaks_daily WHERE day = ?", [day]
    )
    return _DayView(
        level=int(row[0]),
        total_xp=int(row[1]),
        xp_gained=int(row[2]),
        xp_into_level=int(row[3]),
        xp_for_next_level=int(row[4]),
        title=str(row[5]),
        stats=_stat_rows(con, day),
        buffs={r[0]: r[1] for r in buffs},
        quests={r[0]: (float(r[1]), r[2] or "", bool(r[3])) for r in quests},
        streaks={r[0]: (int(r[1]), int(r[2]), bool(r[3])) for r in streaks},
    )


def _zero_view(rules: Rules) -> _DayView:
    zeros = {s.id: 0.0 for s in rules.stats}
    return _DayView(
        level=1,
        total_xp=0,
        xp_gained=0,
        xp_into_level=0,
        xp_for_next_level=xp_to_next_level(1, rules.leveling.base_xp, rules.leveling.growth),
        title=title_for(rules, 1, zeros),
        stats={},
        buffs={},
        quests={},
        streaks={},
    )


def _view_from_result(rules: Rules, result: DayResult) -> _DayView:
    """A `_DayView` from an evaluated day, through the same row conversion (and rounding) as storage."""
    rows: dict[str, list[tuple[Any, ...]]] = {t: [] for t in _TABLES if t not in _NOT_DAY_TABLES}
    _day_rows(result, rows, {b.id: b.kind for b in rules.buffs})
    return _DayView(
        level=result.level,
        total_xp=result.total_xp,
        xp_gained=result.xp_gained,
        xp_into_level=result.xp_into_level,
        xp_for_next_level=result.xp_for_next_level,
        title=result.title,
        stats={r[1]: _StatRow(r[1:]) for r in rows["game_stat_daily"]},
        buffs={r[1]: r[3] for r in rows["game_buffs_daily"]},
        quests={r[1]: (float(r[2]), r[3] or "", bool(r[5])) for r in rows["game_quests_daily"]},
        streaks={r[1]: (int(r[2]), int(r[3]), bool(r[4])) for r in rows["game_streaks_daily"]},
    )


def _history_day(d: DayResult, buff_kinds: Mapping[str, str]) -> schemas.HistoryDay:
    """Same values and order as `_stored_history` builds from the stored rows."""
    kinds: dict[str, Literal["buff", "debuff"]] = {
        b.buff_id: "debuff" if buff_kinds.get(b.buff_id) == "debuff" else "buff"
        for b in sorted(d.buffs, key=lambda b: b.buff_id)
    }
    return schemas.HistoryDay(
        day=d.day,
        level=d.level,
        total_xp=d.total_xp,
        xp_gained=d.xp_gained,
        stats={sid: _r2(d.stats[sid].value) for sid in sorted(d.stats)},
        buffs=list(kinds),
        buff_kinds=kinds,
    )


def _stored_history(con: duckdb.DuckDBPyConnection, start: date, end: date) -> list[schemas.HistoryDay]:
    rows = _fetchall(
        con,
        "SELECT day, level, total_xp, xp_gained FROM game_character_daily "
        "WHERE day BETWEEN ? AND ? ORDER BY day",
        [start, end],
    )
    stats = _fetchall(
        con,
        "SELECT day, stat_id, value FROM game_stat_daily WHERE day BETWEEN ? AND ? ORDER BY stat_id",
        [start, end],
    )
    buffs = _fetchall(
        con,
        "SELECT day, buff_id, kind FROM game_buffs_daily WHERE day BETWEEN ? AND ? ORDER BY buff_id",
        [start, end],
    )
    by_day_stats: dict[date, dict[str, float]] = {}
    for d, sid, value in stats:
        by_day_stats.setdefault(d, {})[sid] = float(value)
    by_day_buffs: dict[date, dict[str, Literal["buff", "debuff"]]] = {}
    for d, bid, kind in buffs:
        by_day_buffs.setdefault(d, {})[bid] = "debuff" if kind == "debuff" else "buff"
    return [
        schemas.HistoryDay(
            day=d,
            level=int(level),
            total_xp=int(total),
            xp_gained=int(gained),
            stats=by_day_stats.get(d, {}),
            buffs=list(by_day_buffs.get(d, {})),
            buff_kinds=by_day_buffs.get(d, {}),
        )
        for d, level, total, gained in rows
    ]


def _meta(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return dict(_fetchall(con, "SELECT key, value FROM game_meta"))


def _generation(meta: Mapping[str, str]) -> str | None:
    return meta.get("generation") or meta.get("computed_at")


def _natural_end(con: duckdb.DuckDBPyConnection, today: date) -> date:
    """Last day a recompute now would store: max(today, last valid data day of this generation)."""
    limit = today + timedelta(days=MAX_FUTURE_DAYS)
    row = _fetchone(con, "SELECT max(day) FROM game_daily_metrics WHERE day <= ?", [limit])
    return today if row is None else max(today, row[0])


def _stat_value(rules: Rules, s: StatRule, row: _StatRow | None) -> schemas.StatValue:
    if row is None:
        nxt = xp_to_next_level(1, rules.leveling.stat_base_xp, rules.leveling.stat_growth)
        return schemas.StatValue(
            id=s.id,
            name=s.name,
            description=s.description,
            icon=s.icon,
            color=s.color,
            value=0.0,
            base_value=0.0,
            modifiers=[],
            level=1,
            xp=0,
            xp_into_level=0,
            xp_for_next_level=nxt,
            delta_7d=0.0,
        )
    return schemas.StatValue(
        id=s.id,
        name=s.name,
        description=s.description,
        icon=s.icon,
        color=s.color,
        value=row.value,
        base_value=row.base_value,
        modifiers=[_modifier(m) for m in row.detail.get("modifiers", [])],
        level=row.level,
        xp=row.xp,
        xp_into_level=row.xp_into_level,
        xp_for_next_level=row.xp_for_next_level,
        delta_7d=row.delta_7d,
    )


def _buff_list(rules: Rules, view: _DayView, day: date) -> list[schemas.Buff]:
    return [_buff(b, day, view.buffs[b.id]) for b in rules.buffs if b.id in view.buffs]


# ---------------------------------------------------------------------- helpers


class _StatRow:
    __slots__ = (
        "base_value",
        "daily_score",
        "delta_7d",
        "detail",
        "level",
        "value",
        "xp",
        "xp_for_next_level",
        "xp_into_level",
    )

    def __init__(self, row: Sequence[Any]) -> None:
        self.value = float(row[1])
        self.base_value = float(row[2])
        self.daily_score = None if row[3] is None else float(row[3])
        self.level = int(row[4])
        self.xp = int(row[5])
        self.xp_into_level = int(row[6])
        self.xp_for_next_level = int(row[7])
        self.delta_7d = float(row[8])
        self.detail: dict[str, Any] = json.loads(row[9]) if row[9] else {}


def _stat_rows(con: duckdb.DuckDBPyConnection, day: date) -> dict[str, _StatRow]:
    rows = _fetchall(
        con,
        "SELECT stat_id, value, base_value, daily_score, level, xp, xp_into_level, xp_for_next_level, "
        "delta_7d, detail FROM game_stat_daily WHERE day = ?",
        [day],
    )
    return {r[0]: _StatRow(r) for r in rows}


def _modifier(m: dict[str, Any]) -> schemas.Modifier:
    return schemas.Modifier(buff_id=m["buff_id"], name=m["name"], multiplier=m["multiplier"])


def _buff(b: BuffRule, day: date, reason: str) -> schemas.Buff:
    effects = [schemas.Modifier(buff_id=b.id, name=b.name, multiplier=e.multiplier) for e in b.effects]
    return schemas.Buff(
        id=b.id,
        name=b.name,
        description=b.description,
        kind=b.kind,
        icon=b.icon,
        effects=effects,
        affected_stats=[e.stat for e in b.effects],
        day=day,
        reason=reason,
    )


def _is_missing_table(exc: duckdb.Error) -> bool:
    return isinstance(exc, duckdb.CatalogException)


def _fetchall(con: duckdb.DuckDBPyConnection, sql: str, params: Sequence[Any] = ()) -> list[Any]:
    """Query an engine table; a table that does not exist yet (never recomputed) reads as empty."""
    try:
        return con.execute(sql, list(params)).fetchall()
    except duckdb.Error as exc:
        if _is_missing_table(exc):
            return []
        raise


def _fetchone(con: duckdb.DuckDBPyConnection, sql: str, params: Sequence[Any] = ()) -> Any:
    rows = _fetchall(con, sql, params)
    if not rows or rows[0][0] is None:
        return None
    return rows[0]


def _read_metrics(
    con: duckdb.DuckDBPyConnection, table: str = "daily_metrics"
) -> dict[date, dict[str, MetricDay]]:
    """`table` is `daily_metrics` (dbt's output) or `game_daily_metrics` (a generation's copy)."""
    if table not in ("daily_metrics", "game_daily_metrics"):
        raise ValueError(table)
    rows = con.execute(
        f'SELECT day, kind, unit, "sum", "avg", "min", "max", "count" FROM {table}'  # noqa: S608 - constant
    ).fetchall()
    out: dict[date, dict[str, MetricDay]] = {}
    for d, kind, unit, s, a, mn, mx, c in rows:
        out.setdefault(d, {})[kind] = MetricDay(float(s), float(a), float(mn), float(mx), int(c), unit)
    return out


def _read_metrics_or_empty(
    con: duckdb.DuckDBPyConnection, table: str = "daily_metrics"
) -> dict[date, dict[str, MetricDay]]:
    try:
        return _read_metrics(con, table)
    except duckdb.CatalogException:  # never built
        return {}


# Presentation rounding: the evaluator keeps full precision; only stored/served values are rounded.
def _r2(value: float) -> float:
    return round(value, 2)


def _input_json(i: InputResult, total_weight: float) -> dict[str, Any]:
    return {
        "metric": i.metric,
        "field": i.field,
        "raw_value": i.raw_value,
        "unit": i.unit,
        "target": i.target,
        "weight": round(i.weight / total_weight, 4) if total_weight else 0.0,
        "score": round(i.score, 4),
        "contribution": _r2(i.contribution),
        "note": i.note,
    }


def _stat_detail(r: StatDayResult) -> str:
    total_weight = sum(i.weight for i in r.inputs)
    return json.dumps(
        {
            "inputs": [_input_json(i, total_weight) for i in r.inputs],
            "modifiers": [
                {"buff_id": m.buff_id, "name": m.name, "multiplier": m.multiplier} for m in r.modifiers
            ],
            "window_days": r.window_days,
            "window_days_with_data": r.window_days_with_data,
            "explanation": r.explanation,
        },
        ensure_ascii=False,
    )


_NOT_DAY_TABLES = ("game_meta", "game_daily_metrics")
"""Tables `_rows` does not fill (written separately by `_write`)."""


def _rows(ev: Evaluation, buff_kinds: Mapping[str, str]) -> dict[str, list[tuple[Any, ...]]]:
    rows: dict[str, list[tuple[Any, ...]]] = {t: [] for t in _TABLES if t not in _NOT_DAY_TABLES}
    for day in ev.days:
        _day_rows(day, rows, buff_kinds)
    rows["game_achievements"] = [
        (a.achievement_id, a.unlocked_on, round(a.progress, 4)) for a in ev.achievements.values()
    ]
    return rows


def _day_rows(d: DayResult, rows: dict[str, list[tuple[Any, ...]]], buff_kinds: Mapping[str, str]) -> None:
    rows["game_character_daily"].append(
        (d.day, d.level, d.total_xp, d.xp_gained, d.xp_into_level, d.xp_for_next_level, d.title)
    )
    for s in d.stats.values():
        rows["game_stat_daily"].append(
            (
                d.day,
                s.stat_id,
                _r2(s.value),
                _r2(s.base_value),
                None if s.daily_score is None else _r2(s.daily_score),
                s.level,
                s.xp,
                s.xp_into_level,
                s.xp_for_next_level,
                _r2(s.delta_7d),
                _stat_detail(s),
            )
        )
    for b in d.buffs:
        kind = buff_kinds.get(b.buff_id, "buff")
        rows["game_buffs_daily"].append((d.day, b.buff_id, kind, b.reason, json.dumps(b.effects)))
    for q in d.quests:
        rows["game_quests_daily"].append(
            (d.day, q.quest_id, q.progress, q.unit, q.has_data, q.completed, q.xp_reward)
        )
    for sk in d.streaks.values():
        rows["game_streaks_daily"].append((d.day, sk.streak_id, sk.current, sk.best, sk.active_today))
    for e in d.ledger:
        rows["game_xp_ledger"].append((d.day, e.source_type, e.source_id, e.stat_id, e.xp))


def _insert(con: duckdb.DuckDBPyConnection, table: str, rows: Sequence[tuple[Any, ...]]) -> None:
    """Multi-row parameterised INSERT in chunks (fast; `table` is one of the constants above)."""
    if not rows:
        return
    width = len(rows[0])
    one = "(" + ", ".join(["?"] * width) + ")"
    for i in range(0, len(rows), _INSERT_CHUNK):
        part = rows[i : i + _INSERT_CHUNK]
        sql = f"INSERT INTO {table} VALUES " + ", ".join([one] * len(part))  # noqa: S608 - constant table
        con.execute(sql, [v for r in part for v in r])


def _atomic_write(path: Path, text: str) -> None:
    """Write to a temp file in the same directory, fsync, then os.replace (atomic on POSIX)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)  # noqa: PTH105 - explicit atomic rename
    except BaseException:
        with contextlib.suppress(OSError):
            Path(tmp).unlink()
        raise


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clip(text: str, limit: int = 300) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
