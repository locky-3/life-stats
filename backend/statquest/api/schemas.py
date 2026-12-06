"""API request/response models.

THIS FILE IS A CONTRACT (owned by the orchestrator). See CONTRACTS.md §4.
`frontend/src/api/types.ts` mirrors it 1:1 — change both together, never one alone.
All JSON field names are snake_case. Dates are ISO `YYYY-MM-DD`, datetimes ISO 8601 with offset.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from statquest.contracts import AttributeValue

StatId = str  # e.g. "STR", "VIT", "INT", "FOCUS", "ENV" — defined by rules.yaml


class ErrorResponse(BaseModel):
    detail: str
    errors: list[str] = Field(default_factory=list)


# --- system -----------------------------------------------------------------


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    demo_mode: bool
    timezone: str
    last_recompute_at: datetime | None = None


class MetricKindInfo(BaseModel):
    id: str
    unit: str
    description: str
    day_anchor: Literal["start", "end"]


# --- connectors -------------------------------------------------------------


class ConfigFieldInfo(BaseModel):
    name: str
    env_var: str
    description: str
    secret: bool
    required: bool
    is_set: bool  # NEVER expose the value itself
    example: str | None = None


class ConnectorInfo(BaseModel):
    id: str
    display_name: str
    description: str
    modes: list[Literal["pull", "push", "stream"]]
    enabled: bool  # will run (configured and allowed by STATQUEST_CONNECTORS / demo mode)
    configured: bool  # all required config fields are set
    config_fields: list[ConfigFieldInfo]
    interval_minutes: int | None
    last_sync_at: datetime | None
    last_status: Literal["ok", "error", "running"] | None
    last_error: str | None
    events_total: int
    push_url: str | None = None  # e.g. "/api/v1/connectors/webhook/push" for PUSH connectors
    docs_url: str | None = None


class GitHubRepository(BaseModel):
    name: str
    private: bool


class GitHubContributionDay(BaseModel):
    day: date
    count: int


class GitHubProfile(BaseModel):
    login: str
    name: str | None
    avatar_id: int | None
    repositories: list[GitHubRepository]
    total_contributions: int | None
    days: list[GitHubContributionDay]
    partial: bool


class SyncRun(BaseModel):
    id: int
    connector_id: str
    trigger: Literal["schedule", "manual", "push", "stream", "startup"]
    started_at: datetime
    finished_at: datetime | None
    status: Literal["running", "ok", "error"]
    events_ingested: int
    error: str | None


class SyncAccepted(BaseModel):
    run_id: int


class PushAccepted(BaseModel):
    accepted: int


class AppleHealthEventsDeleted(BaseModel):
    deleted: int


# --- events / manual entry -------------------------------------------------


class EventOut(BaseModel):
    source: str
    source_event_id: str
    kind: str
    ts: datetime
    end_ts: datetime | None
    value: float
    unit: str
    attributes: dict[str, AttributeValue]
    ingested_at: datetime


class EventsPage(BaseModel):
    items: list[EventOut]
    next_before: datetime | None  # timestamp of the last item (informational / coarse filtering)
    # Opaque lossless cursor (encodes ts, source, source_event_id of the last item). Pass it as `cursor`
    # to fetch the next (older) page. None = no more pages. (decision 0003)
    next_cursor: str | None = None


class ManualEntryIn(BaseModel):
    kind: str  # METRIC_KINDS id or custom.*
    value: float
    unit: str | None = None  # defaults to the kind's canonical unit; required for custom.*
    ts: datetime | None = None  # defaults to now
    end_ts: datetime | None = None
    note: str | None = Field(default=None, max_length=500)


# --- game -----------------------------------------------------------------


class Modifier(BaseModel):
    buff_id: str
    name: str
    multiplier: float  # applied to the stat's base value, e.g. 0.8 = -20%


class StatValue(BaseModel):
    id: StatId
    name: str
    description: str
    icon: str | None
    color: str | None
    value: float  # 0..100 after modifiers
    base_value: float  # 0..100 before modifiers
    modifiers: list[Modifier]
    level: int  # per-stat level from stat XP
    xp: int  # total stat XP
    xp_into_level: int
    xp_for_next_level: int
    delta_7d: float  # value today minus value 7 days ago


class Buff(BaseModel):
    id: str
    name: str
    description: str
    kind: Literal["buff", "debuff"]
    icon: str | None
    effects: list[Modifier]  # one entry per affected stat; Modifier.buff_id == id
    affected_stats: list[StatId]
    day: date
    reason: str  # human explanation, e.g. "Slept 5h 10m (< 6h)"


class Streak(BaseModel):
    id: str
    name: str
    current: int  # consecutive days up to and including the last completed day
    best: int
    active_today: bool  # today's condition already met


class Character(BaseModel):
    name: str
    title: str  # e.g. "Apprentice Coder" — derived by rules
    level: int
    total_xp: int
    xp_into_level: int
    xp_for_next_level: int
    xp_today: int
    stats: list[StatValue]
    active_buffs: list[Buff]
    streaks: list[Streak]
    as_of: date


class StatInput(BaseModel):
    metric: str
    field: Literal["sum", "avg", "min", "max", "count"]
    raw_value: float | None  # None = no data that day
    unit: str
    target: float
    weight: float
    score: float  # 0..1 (capped ratio of raw_value / target, or inverted for lower-is-better)
    contribution: float  # points this input adds to the stat's daily score (0..100 scale)
    note: str | None = None


class StatBreakdown(BaseModel):
    stat_id: StatId
    name: str
    day: date
    value: float
    base_value: float
    daily_score: float  # today's 0..100 score before window smoothing
    window_days: int
    inputs: list[StatInput]
    modifiers: list[Modifier]
    explanation: list[str]  # plain-language bullet points answering "why is my stat X?"


class HistoryDay(BaseModel):
    day: date
    level: int
    total_xp: int
    xp_gained: int
    stats: dict[StatId, float]  # value after modifiers
    buffs: list[str]  # buff ids active that day
    # id -> kind for every id in `buffs` (decision 0006)
    buff_kinds: dict[str, Literal["buff", "debuff"]] = Field(default_factory=dict)


class DailyMetric(BaseModel):
    day: date
    kind: str
    unit: str
    sum: float
    avg: float
    min: float
    max: float
    count: int


class Quest(BaseModel):
    id: str
    title: str
    description: str
    stat: StatId | None
    day: date
    metric: str
    target: float
    progress: float  # current raw value
    unit: str
    completed: bool
    xp_reward: int


class Achievement(BaseModel):
    id: str
    title: str
    description: str
    icon: str | None
    unlocked: bool
    unlocked_on: date | None
    progress: float  # 0..1


class RecomputeResult(BaseModel):
    started_at: datetime
    finished_at: datetime
    days_computed: int
    ok: bool
    error: str | None = None


class RulesDoc(BaseModel):
    text: str  # raw YAML
    path: str


class RulesIn(BaseModel):
    text: str = Field(max_length=200_000)


class RulesValidation(BaseModel):
    valid: bool
    errors: list[str]
