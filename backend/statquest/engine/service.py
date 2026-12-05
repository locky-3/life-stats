"""Engine entry point: the `GameService` implementation (CONTRACTS.md §6).

`recompute()` runs dbt (raw_events -> daily_metrics), evaluates the rules in Python and replaces
every `game_*` table in a single DuckDB transaction, so readers see either the old or the new
state and never a half-written one. Every read method is served from those tables plus a
snapshot of the rules that produced them (stored in `game_meta`).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from statquest.api import schemas
from statquest.contracts import Database, GameService, RulesValidationError
from statquest.engine.dbt_runner import DbtError, DbtRunner, validate_timezone
from statquest.engine.evaluator import (
    DayResult,
    Evaluation,
    InputResult,
    MetricDay,
    StatDayResult,
    evaluate,
    xp_to_next_level,
)
from statquest.engine.fmt import unit_for
from statquest.engine.rules import WEEKDAYS, BuffRule, Rules, StatRule, parse_rules, validate_rules_text

log = logging.getLogger(__name__)

Clock = Callable[[], date]

# Engine-owned tables (CONTRACTS.md §3.3). Table names are constants, never user input.
_TABLES: dict[str, str] = {
    "game_meta": "key VARCHAR PRIMARY KEY, value VARCHAR",
    "game_character_daily": (
        "day DATE PRIMARY KEY, level INTEGER, total_xp BIGINT, xp_gained BIGINT, "
        "xp_into_level BIGINT, xp_for_next_level BIGINT, title VARCHAR"
    ),
    "game_stat_daily": (
        "day DATE, stat_id VARCHAR, value DOUBLE, base_value DOUBLE, daily_score DOUBLE, "
        "level INTEGER, xp BIGINT, xp_into_level BIGINT, xp_for_next_level BIGINT, delta_7d DOUBLE, "
        "detail JSON, PRIMARY KEY (day, stat_id)"
    ),
    "game_buffs_daily": "day DATE, buff_id VARCHAR, reason VARCHAR, effects JSON, PRIMARY KEY (day, buff_id)",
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
        self._cache_lock = threading.Lock()

    # ------------------------------------------------------------------ recompute

    def recompute(self) -> schemas.RecomputeResult:
        started = datetime.now(UTC)
        days = 0
        error: str | None = None
        with self._db.lock:
            try:
                text = self._rules_text_for_recompute()
                rules = parse_rules(text)
                # No DuckDB connection may be open while dbt runs (we hold the lock, so none is).
                self._dbt.run()
                with self._db.connect() as con:
                    metrics = _read_metrics(con)
                evaluation = evaluate(rules, metrics, self._clock())
                with self._db.connect() as con:
                    self._write(con, text, evaluation, started)
                days = len(evaluation.days)
                self._remember_rules(text, rules)
            except RulesValidationError as exc:
                error = "rules are invalid: " + "; ".join(exc.errors[:10])
            except DbtError as exc:
                error = str(exc)
            except Exception as exc:
                log.exception("recompute failed")
                error = f"recompute failed: {type(exc).__name__}: {_clip(str(exc))}"
        if error:
            log.warning("recompute failed: %s", error)
        return schemas.RecomputeResult(
            started_at=started,
            finished_at=datetime.now(UTC),
            days_computed=days,
            ok=error is None,
            error=error,
        )

    def _write(self, con: duckdb.DuckDBPyConnection, rules_text: str, ev: Evaluation, at: datetime) -> None:
        rows = _rows(ev)
        meta = [
            ("rules_hash", _hash(rules_text)),
            ("rules_text", rules_text),
            ("computed_at", at.isoformat()),
            ("first_day", ev.days[0].day.isoformat() if ev.days else ""),
            ("last_day", ev.days[-1].day.isoformat() if ev.days else ""),
        ]
        con.execute("BEGIN TRANSACTION")
        try:
            for table, ddl in _TABLES.items():
                con.execute(f"CREATE OR REPLACE TABLE {table} ({ddl})")
            _insert(con, "game_meta", meta)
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
        errors = validate_rules_text(text)
        if errors:
            raise RulesValidationError(errors)
        _atomic_write(self._rules_path, text)
        result = self.recompute()
        if not result.ok:
            log.warning("rules saved but recompute failed: %s", result.error)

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

    # ------------------------------------------------------------------ reads

    def _today(self) -> date:
        return self._clock()

    def character(self, day: date | None = None) -> schemas.Character:
        day = day or self._today()
        with self._db.connect() as con:
            rules = self._snapshot(con)
            row = _fetchone(
                con,
                "SELECT day, level, total_xp, xp_gained, xp_into_level, xp_for_next_level, title "
                "FROM game_character_daily WHERE day <= ? ORDER BY day DESC LIMIT 1",
                [day],
            )
            data_day: date | None = row[0] if row else None
            stat_rows = _stat_rows(con, data_day) if data_day else {}
            streak_rows = (
                _fetchall(
                    con,
                    "SELECT streak_id, current, best, active_today FROM game_streaks_daily WHERE day = ?",
                    [data_day],
                )
                if data_day
                else []
            )
            buffs = self._buffs(con, rules, day) if rules else []
        name = self._character_name or (rules.character.name if rules else "Adventurer")
        stats = [self._stat_value(rules, s, stat_rows.get(s.id)) for s in rules.stats] if rules else []
        streak_map = {r[0]: r for r in streak_rows}
        streaks = []
        for sk in rules.streaks if rules else []:
            sr = streak_map.get(sk.id)
            exact = data_day == day
            streaks.append(
                schemas.Streak(
                    id=sk.id,
                    name=sk.name,
                    current=int(sr[1]) if sr else 0,
                    best=int(sr[2]) if sr else 0,
                    active_today=bool(sr[3]) if sr and exact else False,
                )
            )
        if row is None:
            base = rules.leveling.base_xp if rules else 100.0
            growth = rules.leveling.growth if rules else 1.15
            level, total, gained, into, nxt = 1, 0, 0, 0, xp_to_next_level(1, base, growth)
            title = rules.character.titles[-1].title if rules and rules.character.titles else "Novice"
        else:
            level, total, gained, into, nxt, title = (
                int(row[1]),
                int(row[2]),
                int(row[3]),
                int(row[4]),
                int(row[5]),
                str(row[6]),
            )
            if data_day != day:
                gained = 0
        return schemas.Character(
            name=name,
            title=title,
            level=level,
            total_xp=total,
            xp_into_level=into,
            xp_for_next_level=nxt,
            xp_today=gained,
            stats=stats,
            active_buffs=buffs,
            streaks=streaks,
            as_of=day,
        )

    def _stat_value(self, rules: Rules | None, s: StatRule, row: _StatRow | None) -> schemas.StatValue:
        if row is None:
            assert rules is not None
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

    def stat_breakdown(self, stat_id: str, day: date | None = None) -> schemas.StatBreakdown:
        day = day or self._today()
        with self._db.connect() as con:
            rules = self._snapshot(con)
            if rules is None:
                raise KeyError(stat_id)
            stat = rules.stat(stat_id)  # KeyError for unknown stats
            row_day = _fetchone(
                con, "SELECT max(day) FROM game_stat_daily WHERE day <= ? AND stat_id = ?", [day, stat_id]
            )
            data_day: date | None = row_day[0] if row_day else None
            row = _stat_rows(con, data_day).get(stat_id) if data_day else None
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
        explanation = list(detail.get("explanation", []))
        if data_day != day:
            explanation.insert(0, f"Showing the last computed day ({data_day}); recompute to update")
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
            explanation=explanation,
        )

    def history(self, start: date, end: date) -> list[schemas.HistoryDay]:
        with self._db.connect() as con:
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
                "SELECT day, buff_id FROM game_buffs_daily WHERE day BETWEEN ? AND ? ORDER BY buff_id",
                [start, end],
            )
        by_day_stats: dict[date, dict[str, float]] = {}
        for d, sid, value in stats:
            by_day_stats.setdefault(d, {})[sid] = float(value)
        by_day_buffs: dict[date, list[str]] = {}
        for d, bid in buffs:
            by_day_buffs.setdefault(d, []).append(bid)
        return [
            schemas.HistoryDay(
                day=d,
                level=int(level),
                total_xp=int(total),
                xp_gained=int(gained),
                stats=by_day_stats.get(d, {}),
                buffs=by_day_buffs.get(d, []),
            )
            for d, level, total, gained in rows
        ]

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
        with self._db.connect() as con:
            rules = self._snapshot(con)
            rows = _fetchall(
                con,
                "SELECT quest_id, progress, unit, completed, xp_reward FROM game_quests_daily WHERE day = ?",
                [day],
            )
        if rules is None:
            return []
        by_id = {r[0]: r for r in rows}
        weekday = WEEKDAYS[day.weekday()]
        out: list[schemas.Quest] = []
        for q in rules.quests:
            if weekday not in q.weekdays:
                continue
            r = by_id.get(q.id)
            out.append(
                schemas.Quest(
                    id=q.id,
                    title=q.title,
                    description=q.description,
                    stat=q.stat,
                    day=day,
                    metric=q.metric,
                    target=q.target,
                    progress=float(r[1]) if r else 0.0,
                    unit=(r[2] if r else None) or unit_for(q.metric),
                    completed=bool(r[3]) if r else False,
                    xp_reward=q.xp,
                )
            )
        return out

    def achievements(self) -> list[schemas.Achievement]:
        with self._db.connect() as con:
            rules = self._snapshot(con)
            rows = _fetchall(con, "SELECT achievement_id, unlocked_on, progress FROM game_achievements")
        if rules is None:
            return []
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
        with self._db.connect() as con:
            rules = self._snapshot(con)
            return self._buffs(con, rules, day) if rules else []

    def _buffs(self, con: duckdb.DuckDBPyConnection, rules: Rules, day: date) -> list[schemas.Buff]:
        rows = _fetchall(con, "SELECT buff_id, reason FROM game_buffs_daily WHERE day = ?", [day])
        reasons = {r[0]: r[1] for r in rows}
        return [_buff(b, day, reasons[b.id]) for b in rules.buffs if b.id in reasons]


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


def _read_metrics(con: duckdb.DuckDBPyConnection) -> dict[date, dict[str, MetricDay]]:
    rows = con.execute(
        'SELECT day, kind, unit, "sum", "avg", "min", "max", "count" FROM daily_metrics'
    ).fetchall()
    out: dict[date, dict[str, MetricDay]] = {}
    for d, kind, unit, s, a, mn, mx, c in rows:
        out.setdefault(d, {})[kind] = MetricDay(float(s), float(a), float(mn), float(mx), int(c), unit)
    return out


def _input_json(i: InputResult, total_weight: float) -> dict[str, Any]:
    return {
        "metric": i.metric,
        "field": i.field,
        "raw_value": i.raw_value,
        "unit": i.unit,
        "target": i.target,
        "weight": round(i.weight / total_weight, 4) if total_weight else 0.0,
        "score": i.score,
        "contribution": i.contribution,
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


def _rows(ev: Evaluation) -> dict[str, list[tuple[Any, ...]]]:
    rows: dict[str, list[tuple[Any, ...]]] = {t: [] for t in _TABLES if t != "game_meta"}
    for day in ev.days:
        _day_rows(day, rows)
    rows["game_achievements"] = [
        (a.achievement_id, a.unlocked_on, a.progress) for a in ev.achievements.values()
    ]
    return rows


def _day_rows(d: DayResult, rows: dict[str, list[tuple[Any, ...]]]) -> None:
    rows["game_character_daily"].append(
        (d.day, d.level, d.total_xp, d.xp_gained, d.xp_into_level, d.xp_for_next_level, d.title)
    )
    for s in d.stats.values():
        rows["game_stat_daily"].append(
            (
                d.day,
                s.stat_id,
                s.value,
                s.base_value,
                s.daily_score,
                s.level,
                s.xp,
                s.xp_into_level,
                s.xp_for_next_level,
                s.delta_7d,
                _stat_detail(s),
            )
        )
    for b in d.buffs:
        rows["game_buffs_daily"].append((d.day, b.buff_id, b.reason, json.dumps(b.effects)))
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
