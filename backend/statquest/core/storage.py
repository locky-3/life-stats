"""DuckDB repositories for raw events and connector operations."""

from __future__ import annotations

import json
from base64 import b64decode, urlsafe_b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from duckdb import DuckDBPyConnection

from statquest.api.schemas import DailyMetric, EventOut, EventsPage, SyncRun
from statquest.connectors.apple_health import is_shortcut_event
from statquest.contracts import METRIC_KINDS, Database, Event, SimpleDatabase

Trigger = Literal["schedule", "manual", "push", "stream", "startup"]
RunStatus = Literal["ok", "error", "running"]
EventCursor = tuple[datetime, str, str]
AppleHealthOrigin = Literal["export", "shortcuts", "all"]
STAGING_BATCH_SIZE = 1_000
END_ANCHORED_KINDS = [kind.id for kind in METRIC_KINDS.values() if kind.day_anchor == "end"]
# Match the dbt models' local day rules on just the selected source's raw events.
SOURCE_EVENTS_BY_DAY = """
    WITH dated AS (
        SELECT CAST(timezone(?, CASE WHEN kind IN (SELECT unnest(?::VARCHAR[]))
            THEN coalesce(end_ts, ts) ELSE ts END) AS DATE) AS local_day,
            source_event_id, kind, ts, end_ts, unit, value
        FROM raw_events
        WHERE source = ? AND (?::VARCHAR[] IS NULL OR kind IN (SELECT unnest(?::VARCHAR[])))
    )
"""


@dataclass(slots=True)
class ConnectorState:
    state: dict[str, Any]
    last_sync_at: datetime | None = None
    last_status: RunStatus | None = None
    last_error: str | None = None
    events_total: int = 0


@contextmanager
def transaction(db: Database) -> Iterator[DuckDBPyConnection]:
    with db.connect() as con:
        con.begin()
        try:
            yield con
        except BaseException:
            con.rollback()
            raise
        else:
            con.commit()


def remove_demo_data(db: Database) -> int:
    with transaction(db) as con:
        row = con.execute("DELETE FROM raw_events WHERE source = 'mock'").fetchone()
        assert row is not None
        deleted = int(row[0])
        if deleted:
            con.execute("DELETE FROM connector_state WHERE connector_id = 'mock'")
            con.execute("DELETE FROM sync_runs WHERE connector_id = 'mock'")
    return deleted


def source_daily_metrics(
    db: Database,
    source: str,
    timezone: str,
    start: date,
    end: date,
    kinds: list[str] | None,
) -> list[DailyMetric]:
    with db.connect() as con:
        rows = con.execute(
            SOURCE_EVENTS_BY_DAY  # noqa: S608 - static SQL with bound parameters
            + """
            SELECT local_day, kind, arg_max(unit, ts), sum(value), avg(value), min(value),
                max(value), count(*)
            FROM dated
            WHERE local_day BETWEEN ? AND ?
            GROUP BY local_day, kind
            ORDER BY local_day, kind
            """,
            [timezone, END_ANCHORED_KINDS, source, kinds, kinds, start, end],
        ).fetchall()
    return [
        DailyMetric(day=day, kind=kind, unit=unit, sum=total, avg=avg, min=low, max=high, count=count)
        for day, kind, unit, total, avg, low, high, count in rows
    ]


def connector_state(db: Database, connector_id: str) -> ConnectorState:
    with db.connect() as con:
        row = con.execute(
            """
            SELECT state, last_sync_at, last_status, last_error, events_total
            FROM connector_state WHERE connector_id = ?
            """,
            [connector_id],
        ).fetchone()
    if row is None:
        return ConnectorState(state={})
    state, last_sync_at, last_status, last_error, events_total = row
    return ConnectorState(
        json.loads(state) if state else {}, last_sync_at, last_status, last_error, events_total
    )


def begin_run(db: Database, connector_id: str, trigger: Trigger) -> int:
    with transaction(db) as con:
        row = con.execute(
            """
            INSERT INTO sync_runs (connector_id, trigger, started_at, status)
            VALUES (?, ?, ?, 'running') RETURNING id
            """,
            [connector_id, trigger, datetime.now(UTC)],
        ).fetchone()
        assert row is not None
        con.execute(
            """
            INSERT INTO connector_state (connector_id, last_status) VALUES (?, 'running')
            ON CONFLICT (connector_id) DO UPDATE SET last_status = 'running', last_error = NULL
            """,
            [connector_id],
        )
        return int(row[0])


def recover_runs(db: Database) -> None:
    with transaction(db) as con:
        con.execute(
            """
            UPDATE sync_runs SET status = 'error', finished_at = ?, error = 'Sync interrupted'
            WHERE status = 'running'
            """,
            [datetime.now(UTC)],
        )
        con.execute(
            """
            UPDATE connector_state SET last_status = 'error', last_error = 'Sync interrupted'
            WHERE last_status = 'running'
            """
        )


def last_pull_started_at(db: Database, connector_id: str) -> datetime | None:
    with db.connect() as con:
        row = con.execute(
            """
            SELECT max(started_at) FROM sync_runs
            WHERE connector_id = ? AND trigger IN ('startup', 'schedule', 'manual') AND status = 'ok'
            """,
            [connector_id],
        ).fetchone()
    result: datetime | None = row[0] if row is not None else None
    return result


def event_out(row: tuple[Any, ...]) -> EventOut:
    source, source_event_id, kind, ts, end_ts, value, unit, attributes, ingested_at = row
    return EventOut(
        source=source,
        source_event_id=source_event_id,
        kind=kind,
        ts=ts,
        end_ts=end_ts,
        value=value,
        unit=unit,
        attributes=json.loads(attributes) if attributes else {},
        ingested_at=ingested_at,
    )


def upsert_events(con: DuckDBPyConnection, events: list[Event], now: datetime) -> None:
    con.execute("""
        CREATE TEMP TABLE staged_events AS
        SELECT source, source_event_id, kind, ts, end_ts, value, unit, attributes,
               0::BIGINT AS batch_position
        FROM raw_events LIMIT 0
    """)
    for offset in range(0, len(events), STAGING_BATCH_SIZE):
        batch = events[offset : offset + STAGING_BATCH_SIZE]
        con.execute(
            """
            INSERT INTO staged_events
            SELECT unnest(?::VARCHAR[]), unnest(?::VARCHAR[]), unnest(?::VARCHAR[]),
                   unnest(?::TIMESTAMPTZ[]), unnest(?::TIMESTAMPTZ[]), unnest(?::DOUBLE[]),
                   unnest(?::VARCHAR[]), unnest(?::JSON[]), unnest(?::BIGINT[])
            """,
            [
                [event.source for event in batch],
                [event.source_event_id for event in batch],
                [event.kind for event in batch],
                [event.ts for event in batch],
                [event.end_ts for event in batch],
                [event.value for event in batch],
                [event.unit for event in batch],
                [json.dumps(event.attributes, allow_nan=False) for event in batch],
                list(range(offset, offset + len(batch))),
            ],
        )
    con.execute(
        """
        INSERT INTO raw_events
            (source, source_event_id, kind, ts, end_ts, value, unit, attributes, ingested_at)
        SELECT source, source_event_id, kind, ts, end_ts, value, unit, attributes, ?
        FROM staged_events
        QUALIFY row_number() OVER (PARTITION BY source, source_event_id ORDER BY batch_position DESC) = 1
        ON CONFLICT (source, source_event_id) DO UPDATE SET
            kind = excluded.kind, ts = excluded.ts, end_ts = excluded.end_ts,
            value = excluded.value, unit = excluded.unit, attributes = excluded.attributes,
            ingested_at = excluded.ingested_at
        """,
        [now],
    )
    con.execute("DROP TABLE staged_events")


def finish_run(
    db: Database,
    run_id: int,
    connector_id: str,
    *,
    events: list[Event] | None = None,
    state: dict[str, Any] | None = None,
    error: str | None = None,
    return_event: bool = False,
) -> EventOut | None:
    now = datetime.now(UTC)
    status = "ok" if error is None else "error"
    result = None
    with transaction(db) as con:
        row = con.execute(
            """
            UPDATE sync_runs SET finished_at = ?, status = ?, events_ingested = ?, error = ?
            WHERE id = ? AND status = 'running' RETURNING id
            """,
            [now, status, len(events or []), error, run_id],
        ).fetchone()
        if row is None:
            return None
        if events:
            upsert_events(con, events, now)
            if return_event:
                result = EventOut(**events[0].model_dump(), ingested_at=now)
        if error is None:
            con.execute(
                """
                UPDATE connector_state SET
                    state = coalesce(?, state), last_sync_at = ?, last_status = 'ok', last_error = NULL,
                    events_total = (SELECT count(*) FROM raw_events WHERE source = ?)
                WHERE connector_id = ?
                """,
                [
                    json.dumps(state, allow_nan=False) if state is not None else None,
                    now,
                    connector_id,
                    connector_id,
                ],
            )
        else:
            con.execute(
                """
                UPDATE connector_state SET last_status = 'error', last_error = ? WHERE connector_id = ?
                """,
                [error, connector_id],
            )
    return result


def sync_runs(db: Database, connector_id: str, limit: int) -> list[SyncRun]:
    with db.connect() as con:
        result = con.execute(
            """
            SELECT id, connector_id, trigger, started_at, finished_at, status, events_ingested, error
            FROM sync_runs WHERE connector_id = ? ORDER BY id DESC LIMIT ?
            """,
            [connector_id, limit],
        )
        columns = [column[0] for column in result.description]
        return [SyncRun.model_validate(dict(zip(columns, row, strict=True))) for row in result.fetchall()]


def decode_event_cursor(cursor: str) -> EventCursor:
    if not cursor or len(cursor) > 8_192:
        raise ValueError("Invalid event cursor")
    values = json.loads(b64decode(cursor, altchars=b"-_", validate=True).decode())
    if not isinstance(values, list) or len(values) != 3 or not all(isinstance(v, str) for v in values):
        raise ValueError("Invalid event cursor")
    timestamp, source, event_id = values
    ts = datetime.fromisoformat(timestamp)
    if ts.utcoffset() is None or not 1 <= len(event_id) <= 256:
        raise ValueError("Invalid event cursor")
    event_id.encode()  # Reject escaped lone surrogates before binding the id to DuckDB.
    return ts.astimezone(UTC), source, event_id


def events_page(
    db: Database,
    source: str | None,
    kind: str | None,
    before: datetime | None,
    limit: int,
    *,
    cursor: EventCursor | None = None,
) -> EventsPage:
    cursor_ts, cursor_source, cursor_id = cursor or (None, None, None)
    with db.connect() as con:
        rows = con.execute(
            """
            SELECT source, source_event_id, kind, ts, end_ts, value, unit, attributes, ingested_at
            FROM raw_events
            WHERE (? IS NULL OR source = ?) AND (? IS NULL OR kind = ?) AND (? IS NULL OR ts < ?)
              AND (? IS NULL OR (ts, source, source_event_id) < (?::TIMESTAMPTZ, ?::VARCHAR, ?::VARCHAR))
            ORDER BY ts DESC, source DESC, source_event_id DESC LIMIT ?
            """,
            [
                source,
                source,
                kind,
                kind,
                before,
                before,
                cursor_ts,
                cursor_ts,
                cursor_source,
                cursor_id,
                limit + 1,
            ],
        ).fetchall()
    items = [event_out(row) for row in rows[:limit]]
    if len(rows) <= limit:
        return EventsPage(items=items, next_before=None)
    last = items[-1]
    key = json.dumps([last.ts.isoformat(), last.source, last.source_event_id])
    return EventsPage(items=items, next_before=last.ts, next_cursor=urlsafe_b64encode(key.encode()).decode())


def delete_manual_event(db: Database, source_event_id: str) -> bool:
    with transaction(db) as con:
        if (
            con.execute(
                "DELETE FROM raw_events WHERE source = 'manual' AND source_event_id = ? RETURNING source",
                [source_event_id],
            ).fetchone()
            is None
        ):
            return False
        con.execute(
            """
            UPDATE connector_state
            SET events_total = (SELECT count(*) FROM raw_events WHERE source = 'manual')
            WHERE connector_id = 'manual'
            """
        )
    return True


def delete_apple_health_events(
    db: Database,
    timezone: str,
    start: date,
    end: date,
    kinds: list[str] | None,
    origin: AppleHealthOrigin,
) -> int:
    params = [timezone, END_ANCHORED_KINDS, "apple_health", kinds, kinds, start, end]
    with transaction(db) as con:
        if origin == "all":
            result = con.execute(
                SOURCE_EVENTS_BY_DAY  # noqa: S608 - static SQL with bound parameters
                + """
                DELETE FROM raw_events WHERE source = 'apple_health' AND source_event_id IN (
                    SELECT source_event_id FROM dated WHERE local_day BETWEEN ? AND ?
                )
                """,
                params,
            ).fetchone()
        else:
            rows = con.execute(
                SOURCE_EVENTS_BY_DAY  # noqa: S608 - static SQL with bound parameters
                + """
                SELECT source_event_id, kind, ts, end_ts, value
                FROM dated WHERE local_day BETWEEN ? AND ?
                """,
                params,
            ).fetchall()
            ids = [row[0] for row in rows if is_shortcut_event(*row) == (origin == "shortcuts")]
            if not ids:
                return 0
            result = con.execute(
                """
                DELETE FROM raw_events WHERE source = 'apple_health'
                    AND source_event_id IN (SELECT unnest(?::VARCHAR[]))
                """,
                [ids],
            ).fetchone()
        assert result is not None
        deleted = int(result[0])
        if deleted:
            con.execute(
                """
                UPDATE connector_state
                SET events_total = (SELECT count(*) FROM raw_events WHERE source = 'apple_health')
                WHERE connector_id = 'apple_health'
                """
            )
    return deleted


class StatquestDatabase(SimpleDatabase):
    def initialize(self) -> None:
        self.init_schema()
        recover_runs(self)
