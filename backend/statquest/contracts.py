"""Shared contracts for Statquest.

THIS FILE IS A CONTRACT. It is owned by the orchestrator. Workstreams must not edit it;
propose changes in `.agents/proposals/<ws>-<topic>.md` instead. See CONTRACTS.md.

It defines:
- the metric-kind catalogue (canonical units, day anchoring),
- the normalized `Event` every connector emits,
- the `Connector` base class every connector implements,
- the `Database` protocol the engine and core share,
- the `GameService` protocol the engine implements and the API consumes.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import threading
from abc import ABC
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

if TYPE_CHECKING:
    import duckdb

    from statquest.api import schemas

# ---------------------------------------------------------------------------
# Metric kinds
# ---------------------------------------------------------------------------

DayAnchor = Literal["start", "end"]
"""Which timestamp decides an event's local calendar day: `ts` (start) or `end_ts` (end)."""


@dataclass(frozen=True, slots=True)
class MetricKind:
    id: str
    unit: str
    description: str
    day_anchor: DayAnchor = "start"


METRIC_KINDS: dict[str, MetricKind] = {
    k.id: k
    for k in [
        # Body / training (STR)
        MetricKind("steps", "count", "Steps walked."),
        MetricKind("workout", "minutes", "Workout duration. attributes: sport, distance_m, calories."),
        MetricKind("distance", "meters", "Distance covered on foot/bike."),
        MetricKind("active_energy", "kcal", "Active energy burned."),
        # Recovery (VIT)
        MetricKind("sleep", "minutes", "Time asleep for one sleep session.", day_anchor="end"),
        MetricKind("resting_hr", "bpm", "Resting heart rate sample."),
        MetricKind("hrv", "ms", "Heart-rate variability (SDNN) sample."),
        # Learning / coding (INT)
        MetricKind("commit", "count", "Git commits. attributes: repo."),
        MetricKind(
            "pull_request", "count", "Pull request events. attributes: repo, action (opened|merged|reviewed)."
        ),
        MetricKind("coding_time", "minutes", "Time coding. attributes: language, project."),
        MetricKind("learning", "minutes", "Deliberate learning (reading, courses). attributes: topic."),
        # Focus (FOCUS)
        MetricKind("screen_time", "minutes", "Total screen time."),
        MetricKind("deep_work", "minutes", "Uninterrupted focused work."),
        MetricKind("music_listen", "minutes", "Music listened to. attributes: track, artist, genre."),
        # Environment (ENV)
        MetricKind("co2", "ppm", "Indoor CO2 concentration sample."),
        MetricKind("temperature", "celsius", "Indoor temperature sample."),
        MetricKind("humidity", "percent", "Indoor relative humidity sample."),
        # Misc
        MetricKind("mood", "score", "Self-reported mood, 1 (bad) to 5 (great)."),
    ]
}

CUSTOM_KIND_PREFIX = "custom."
"""Kinds starting with `custom.` (e.g. `custom.pushups`) are allowed with any unit."""

_CUSTOM_RE = re.compile(r"^custom\.[a-z0-9][a-z0-9_]{0,62}$")


def is_valid_kind(kind: str) -> bool:
    return kind in METRIC_KINDS or bool(_CUSTOM_RE.match(kind))


def day_anchor_for(kind: str) -> DayAnchor:
    mk = METRIC_KINDS.get(kind)
    return mk.day_anchor if mk else "start"


# ---------------------------------------------------------------------------
# Normalized event
# ---------------------------------------------------------------------------

AttributeValue = str | int | float | bool | None


class Event(BaseModel):
    """One normalized measurement. The ONLY thing connectors produce.

    Identity is (source, source_event_id): re-ingesting the same pair overwrites the row,
    so connectors must derive `source_event_id` deterministically from upstream data.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$", description="Connector id.")
    source_event_id: str = Field(min_length=1, max_length=256)
    kind: str
    ts: datetime = Field(description="Start (or sample) time. Must be timezone-aware.")
    end_ts: datetime | None = Field(default=None, description="End time for durations. tz-aware.")
    value: float
    unit: str
    attributes: dict[str, AttributeValue] = Field(default_factory=dict)

    @field_validator("ts", "end_ts")
    @classmethod
    def _tz_aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and (v.tzinfo is None or v.utcoffset() is None):
            raise ValueError("timestamps must be timezone-aware")
        return v

    @field_validator("value")
    @classmethod
    def _finite(cls, v: float) -> float:
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("value must be finite")
        return v

    @model_validator(mode="after")
    def _check_kind_unit(self) -> Event:
        if not is_valid_kind(self.kind):
            raise ValueError(f"unknown metric kind {self.kind!r}")
        mk = METRIC_KINDS.get(self.kind)
        if mk is not None and self.unit != mk.unit:
            raise ValueError(f"kind {self.kind!r} requires unit {mk.unit!r}, got {self.unit!r}")
        if self.end_ts is not None and self.end_ts < self.ts:
            raise ValueError("end_ts must be >= ts")
        if len(self.attributes) > 32:
            raise ValueError("at most 32 attributes")
        return self


# ---------------------------------------------------------------------------
# Connector interface
# ---------------------------------------------------------------------------


class ConnectorMode(StrEnum):
    PULL = "pull"  # periodic polling of an upstream API: implement `pull`
    PUSH = "push"  # receives HTTP payloads (webhooks, file imports): implement `handle_push`
    STREAM = "stream"  # long-lived subscription (e.g. MQTT): implement `stream`


@dataclass(frozen=True, slots=True)
class ConfigField:
    """A setting the connector reads from the environment.

    The env var name is always `STATQUEST_<CONNECTOR_ID>_<NAME>` upper-cased,
    e.g. connector `github`, field `token` -> `STATQUEST_GITHUB_TOKEN`.
    """

    name: str
    description: str
    secret: bool = False
    required: bool = True
    default: str | None = None
    example: str | None = None

    def env_var(self, connector_id: str) -> str:
        return f"STATQUEST_{connector_id}_{self.name}".upper()


@dataclass(frozen=True, slots=True)
class ConnectorSettings:
    """Resolved settings handed to a connector instance by the registry."""

    values: Mapping[str, str]
    timezone: str = "UTC"
    data_dir: Path = Path("./data")

    def get(self, name: str, default: str | None = None) -> str | None:
        return self.values.get(name, default)

    def require(self, name: str) -> str:
        v = self.values.get(name)
        if v is None or v == "":
            raise ConnectorConfigError(f"missing required setting {name!r}")
        return v


@dataclass(slots=True)
class PullResult:
    events: list[Event]
    state: dict[str, Any] = field(default_factory=dict)
    """Opaque JSON-serialisable cursor persisted by core and passed back on the next pull."""


@dataclass(frozen=True, slots=True)
class PushPayload:
    """An inbound HTTP payload. Exactly one of `body` / `file_path` is set.

    `file_path` is used for large uploads (e.g. Apple Health export.xml / export.zip),
    which core streams to a temp file first. The connector must not delete it.
    Import time bounds and kind filters apply only to Apple Health file uploads.
    """

    content_type: str
    headers: Mapping[str, str]
    body: bytes | None = None
    file_path: Path | None = None
    filename: str | None = None
    import_since: datetime | None = None
    import_until: datetime | None = None
    import_kinds: frozenset[str] | None = None


@dataclass(frozen=True, slots=True)
class HealthStatus:
    ok: bool
    message: str = ""


class ConnectorError(Exception):
    """Base error. Core records `str(exc)` as last_error; never put secrets in it."""


class ConnectorConfigError(ConnectorError):
    pass


class ConnectorAuthError(ConnectorError):
    pass


class PayloadError(ConnectorError):
    """Invalid push payload; the API maps it to HTTP 400/422."""


EmitFn = Callable[[list[Event]], Awaitable[None]]


class Connector(ABC):
    """Base class for all data-source connectors.

    A connector lives in `backend/statquest/connectors/<id>/` and its package
    `__init__.py` exposes `CONNECTOR: type[Connector]`. Connectors never touch the
    database: they return/emit `Event`s and core persists them.
    """

    id: ClassVar[str]
    display_name: ClassVar[str]
    description: ClassVar[str]
    modes: ClassVar[frozenset[ConnectorMode]]
    config_fields: ClassVar[tuple[ConfigField, ...]] = ()
    default_interval_minutes: ClassVar[int | None] = None  # for PULL connectors
    docs_url: ClassVar[str | None] = None  # relative path in repo, e.g. "docs/connectors/github.md"

    def __init__(self, settings: ConnectorSettings) -> None:
        self.settings = settings

    @classmethod
    def is_configured(cls, env: Mapping[str, str]) -> bool:
        """True when every required field has a value (env or default)."""
        return all((env.get(f.env_var(cls.id)) or f.default) for f in cls.config_fields if f.required)

    async def pull(self, since: datetime | None, state: dict[str, Any]) -> PullResult:
        """Fetch new events. `since` is the last successful sync time (None on first run;
        then backfill a sensible window, max 90 days). Must be idempotent."""
        raise NotImplementedError

    async def handle_push(self, payload: PushPayload) -> list[Event]:
        """Parse an inbound payload into events. Raise PayloadError on bad input."""
        raise NotImplementedError

    async def stream(self, emit: EmitFn, stop: asyncio.Event) -> None:
        """Run until `stop` is set, calling `emit` with batches of events.
        Must reconnect with backoff on transient failures."""
        raise NotImplementedError

    async def check(self) -> HealthStatus:
        """Cheap connectivity/credential check used by the settings page."""
        return HealthStatus(ok=True)


# ---------------------------------------------------------------------------
# Storage protocol (implemented by core, used by engine)
# ---------------------------------------------------------------------------

SCHEMA_SQL_PATH = Path(__file__).with_name("schema.sql")


@runtime_checkable
class Database(Protocol):
    """Process-wide access to the single DuckDB file.

    DuckDB allows one writer process. All access goes through `connect()`, which holds
    `lock` for the connection's lifetime, so dbt (run in-process by the engine while
    holding `lock` and no other connection) never collides with ingestion.
    """

    path: Path
    lock: threading.RLock

    def connect(self) -> contextlib.AbstractContextManager[duckdb.DuckDBPyConnection]: ...


class SimpleDatabase:
    """Reference implementation of `Database`. Core may subclass or replace it.
    Tests in any workstream may use it directly."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    @contextlib.contextmanager
    def connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        import duckdb

        with self.lock:
            con = duckdb.connect(str(self.path))
            try:
                yield con
            finally:
                con.close()

    def init_schema(self) -> None:
        with self.connect() as con:
            con.execute(SCHEMA_SQL_PATH.read_text())


# ---------------------------------------------------------------------------
# Game service (implemented by engine, consumed by API)
# ---------------------------------------------------------------------------


class RulesValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@runtime_checkable
class GameService(Protocol):
    """Everything the API needs from the game engine. `day=None` means "today" in the
    configured timezone."""

    def recompute(self) -> schemas.RecomputeResult:
        """Run dbt (raw -> daily metrics) and evaluate rules into game tables.
        Holds `Database.lock` for the duration."""
        ...

    def character(self, day: date | None = None) -> schemas.Character: ...

    def stat_breakdown(self, stat_id: str, day: date | None = None) -> schemas.StatBreakdown:
        """Raise KeyError for an unknown stat."""
        ...

    def history(self, start: date, end: date) -> list[schemas.HistoryDay]: ...

    def daily_metrics(
        self, start: date, end: date, kinds: list[str] | None = None
    ) -> list[schemas.DailyMetric]: ...

    def quests(self, day: date | None = None) -> list[schemas.Quest]: ...

    def achievements(self) -> list[schemas.Achievement]: ...

    def buffs(self, day: date | None = None) -> list[schemas.Buff]: ...

    def rules_text(self) -> str: ...

    def validate_rules(self, text: str) -> list[str]:
        """Return a list of human-readable errors; empty list = valid."""
        ...

    def save_rules(self, text: str) -> None:
        """Validate, atomically write the rules file, then recompute.
        Raise RulesValidationError if invalid."""
        ...
