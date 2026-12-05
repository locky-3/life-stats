# Writing a connector

A connector turns one data source into normalized `Event`s. It is **one folder** with one class, plus its tests
and a docs page. Core discovers it automatically, reads its settings from the environment, schedules it,
stores what it returns, and shows it on the Connectors page. Connectors never touch the database.

```
backend/statquest/connectors/<id>/__init__.py   # exports CONNECTOR = <YourClass>
backend/tests/connectors/<id>/test_<id>.py      # pytest + respx, never the network
docs/connectors/<id>.md                         # user-facing setup guide
```

Everything here is pinned by [`backend/statquest/contracts.py`](backend/statquest/contracts.py) and
[CONTRACTS.md §2–3](CONTRACTS.md#2-connector-interface). Read the existing connectors for real examples:
`github`/`wakatime` (PULL over HTTP), `webhook`/`manual` (PUSH), `apple_health` (PUSH with file uploads),
`mqtt` (STREAM), `spotify`/`strava` (PULL with OAuth refresh tokens and an authorize helper).

## The interface

```python
class Connector(ABC):
    id: ClassVar[str]                          # ^[a-z][a-z0-9_]{1,31}$, same as the folder name
    display_name: ClassVar[str]
    description: ClassVar[str]                 # one sentence, shown in the UI and .env.example
    modes: ClassVar[frozenset[ConnectorMode]]  # any of PULL, PUSH, STREAM
    config_fields: ClassVar[tuple[ConfigField, ...]] = ()
    default_interval_minutes: ClassVar[int | None] = None   # PULL only; core falls back to 15
    docs_url: ClassVar[str | None] = None      # "docs/connectors/<id>.md"

    def __init__(self, settings: ConnectorSettings) -> None              # stores self.settings
    async def pull(self, since: datetime | None, state: dict) -> PullResult  # PULL
    async def handle_push(self, payload: PushPayload) -> list[Event]     # PUSH
    async def stream(self, emit: EmitFn, stop: asyncio.Event) -> None    # STREAM
    async def check(self) -> HealthStatus                                # optional, cheap
```

Implement the method for each mode you declare. The base class methods raise `NotImplementedError`.

| Mode | Called by core | You return |
|---|---|---|
| `PULL` | on startup, every `default_interval_minutes` (user override: `STATQUEST_<ID>_INTERVAL_MINUTES`), and on "Sync now" | `PullResult(events, state)`. `since` is the last successful sync (`None` the first time). `state` is the JSON dict you returned last time: use it for cursors and ETags. |
| `PUSH` | `POST /api/v1/connectors/<id>/push` (bearer token checked by core, body ≤ 5 MB) and `POST /api/v1/connectors/<id>/import` (multipart upload streamed to a temp file) | `list[Event]` parsed from `PushPayload` (`body` **or** `file_path`, never both). |
| `STREAM` | once, as a long-running task, restarted if it crashes | nothing; call `await emit([...])` with batches and return when `stop` is set. |

## `Event`

```python
Event(
    source="pomodoro",               # your connector id
    source_event_id="s1",            # deterministic: (source, source_event_id) is the primary key
    kind="deep_work",                # a metric kind (below) or custom.<name>
    ts=started_at,                   # timezone-aware
    end_ts=ended_at,                 # optional, for durations; >= ts
    value=25.0,                      # finite float, in the kind's canonical unit
    unit="minutes",                  # must equal the canonical unit for built-in kinds
    attributes={"label": "writing"}, # ≤ 32 scalar values (str, int, float, bool, None)
)
```

`Event` is a frozen pydantic model and validates all of this on construction. Re-ingesting the same
`(source, source_event_id)` **overwrites** the row, which is what makes re-syncs idempotent.

### Metric kinds

| kind | unit | | kind | unit |
|---|---|---|---|---|
| `steps` | count | | `screen_time` | minutes |
| `workout` | minutes | | `deep_work` | minutes |
| `distance` | meters | | `music_listen` | minutes |
| `active_energy` | kcal | | `co2` | ppm |
| `sleep` | minutes (day = **end** of sleep) | | `temperature` | celsius |
| `resting_hr` | bpm | | `humidity` | percent |
| `hrv` | ms | | `mood` | score (1–5) |
| `commit` | count | | `learning` | minutes |
| `pull_request` | count | | `coding_time` | minutes |

Plus `custom.<name>` (`^custom\.[a-z0-9][a-z0-9_]{0,62}$`) with any unit. The day an event counts toward is
the local date (in `STATQUEST_TIMEZONE`) of `ts`, or of `end_ts` for sleep. `GET /api/v1/metric-kinds` lists
them with descriptions and suggested attributes.

## Configuration: `ConfigField` → environment variable

```python
config_fields = (
    ConfigField("base_url", "Timer server URL", example="http://timer.local:8000"),
    ConfigField("api_token", "API token from the timer's settings page", secret=True),
    ConfigField("label_filter", "Only count sessions with this label", required=False, default=""),
)
```

* Field `api_token` of connector `pomodoro` is read from **`STATQUEST_POMODORO_API_TOKEN`** (`ConfigField.env_var`).
* Read values with `self.settings.require("api_token")` (raises `ConnectorConfigError` if empty) or
  `self.settings.get("label_filter", "")`. `self.settings.timezone` and `self.settings.data_dir` are there too.
* A connector is **configured** when every `required` field has a value or a default, and it then runs
  automatically (subject to the `STATQUEST_CONNECTORS` allowlist). Configuring any PULL/STREAM connector turns
  demo mode off.
* `secret=True` values come only from the environment. Core redacts them from stored errors, and the API only
  ever reports `is_set`. Still: **never** put a secret in a log line or exception message.
* After adding fields, run `make env` to regenerate `.env.example` (CI checks it is up to date). Secrets are
  written blank; `example` values appear only as comments.

## Rules every connector follows

1. **Deterministic ids.** `source_event_id` is the upstream id or a hash of stable fields.
2. **Bounded backfill.** `pull(since=None)` fetches at most 90 days. Keep cursors in `state`.
3. **HTTP** via `httpx.AsyncClient` with a timeout of at most 30 s. HTTP 429 → raise `ConnectorError` with a
   retry hint; core retries at the next interval.
4. **Errors:** `ConnectorAuthError` (bad credentials), `ConnectorConfigError` (missing/invalid settings),
   `PayloadError` (bad push input; the API answers 400), `ConnectorError` (anything else). Core records
   `str(exc)` as the connector's last error, so keep messages short, useful and secret-free.
5. **Untrusted input:** XML only via `defusedxml`; never `pickle`, `yaml.load` or `eval`; enforce size limits.
6. **Timezones:** timestamps must be tz-aware. If upstream gives local times without an offset, use
   `ZoneInfo(self.settings.timezone)`.
7. **No network in tests.** Use `respx` for HTTP and fixtures or fakes for everything else.

## A complete PULL connector

An imaginary self-hosted Pomodoro timer exposes
`GET /api/sessions?since=<ISO 8601>` → `{"sessions": [{"id", "started_at", "ended_at", "label"}]}`.
Each finished session becomes `deep_work` minutes.

`backend/statquest/connectors/pomodoro/__init__.py`:

```python
"""Pull finished focus sessions from a self-hosted Pomodoro timer (an imaginary example API).

GET {base_url}/api/sessions?since=<ISO 8601>  ->  {"sessions": [{"id", "started_at", "ended_at", "label"}]}
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from statquest.contracts import (
    ConfigField,
    Connector,
    ConnectorAuthError,
    ConnectorError,
    ConnectorMode,
    Event,
    HealthStatus,
    PullResult,
)

BACKFILL = timedelta(days=90)  # CONTRACTS §2 rule 2: never backfill more than 90 days
TIMEOUT = httpx.Timeout(20.0)  # rule 3: always a timeout, at most 30 s


class _Session(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    started_at: AwareDatetime
    ended_at: AwareDatetime
    label: str | None = Field(default=None, max_length=200)


class _Page(BaseModel):
    sessions: list[_Session]


class PomodoroConnector(Connector):
    id = "pomodoro"
    display_name = "Pomodoro"
    description = "Count finished focus sessions from a self-hosted Pomodoro timer as deep work."
    modes = frozenset({ConnectorMode.PULL})
    config_fields = (
        ConfigField("base_url", "Timer server URL", example="http://timer.local:8000"),
        ConfigField("api_token", "API token from the timer's settings page", secret=True),
    )
    default_interval_minutes = 30
    docs_url = "docs/connectors/pomodoro.md"

    async def pull(self, since: datetime | None, state: dict[str, Any]) -> PullResult:
        cursor = state.get("cursor")
        start = datetime.fromisoformat(cursor) if cursor else datetime.now(UTC) - BACKFILL
        page = await self._sessions(start)
        events = [
            Event(
                source=self.id,
                source_event_id=s.id,  # rule 1: deterministic, so re-syncs overwrite instead of duplicating
                kind="deep_work",
                ts=s.started_at,
                end_ts=s.ended_at,
                value=round((s.ended_at - s.started_at).total_seconds() / 60, 2),
                unit="minutes",
                attributes={"label": s.label},
            )
            for s in page.sessions
            if s.ended_at > s.started_at
        ]
        newest = max((s.ended_at for s in page.sessions), default=start)
        return PullResult(events=events, state={"cursor": newest.isoformat()})

    async def check(self) -> HealthStatus:
        try:
            await self._sessions(datetime.now(UTC))
        except ConnectorError as exc:
            return HealthStatus(ok=False, message=str(exc))
        return HealthStatus(ok=True)

    async def _sessions(self, since: datetime) -> _Page:
        base_url = self.settings.require("base_url").rstrip("/")
        headers = {"Authorization": f"Bearer {self.settings.require('api_token')}"}
        async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=TIMEOUT) as client:
            try:
                response = await client.get("/api/sessions", params={"since": since.isoformat()})
            except httpx.HTTPError as exc:
                # Never include the request (it carries the token) in the message.
                raise ConnectorError(f"timer server unreachable ({type(exc).__name__})") from None
        if response.status_code in (401, 403):
            raise ConnectorAuthError("the timer rejected the API token")
        if response.status_code == 429:
            raise ConnectorError("rate limited by the timer server; retrying next interval")
        if response.status_code != 200:
            raise ConnectorError(f"timer server returned HTTP {response.status_code}")
        try:
            return _Page.model_validate_json(response.content)
        except ValidationError:
            raise ConnectorError("unexpected response from the timer server") from None


CONNECTOR = PomodoroConnector
```

### Its test

`backend/tests/connectors/pomodoro/test_pomodoro.py` (pytest-asyncio runs in auto mode, so `async def` tests
just work; `respx` intercepts every `httpx` request, and an unmocked request fails the test):

```python
from datetime import UTC, datetime

import httpx
import pytest
import respx

from statquest.connectors.pomodoro import CONNECTOR
from statquest.contracts import ConnectorAuthError, ConnectorConfigError, ConnectorSettings

BASE = "http://timer.invalid"
TOKEN = "pomo_FAKE_TEST_TOKEN"


def make(**values: str) -> CONNECTOR:
    return CONNECTOR(ConnectorSettings({"base_url": BASE, "api_token": TOKEN, **values}))


@respx.mock
async def test_pull_maps_sessions_and_advances_the_cursor() -> None:
    route = respx.get(f"{BASE}/api/sessions").mock(
        return_value=httpx.Response(
            200,
            json={
                "sessions": [
                    {
                        "id": "s1",
                        "started_at": "2026-12-01T09:00:00+01:00",
                        "ended_at": "2026-12-01T09:25:00+01:00",
                        "label": "writing",
                    }
                ]
            },
        )
    )
    result = await make().pull(None, {})

    assert route.calls.last.request.headers["Authorization"] == f"Bearer {TOKEN}"
    (event,) = result.events
    assert (event.source, event.source_event_id, event.kind) == ("pomodoro", "s1", "deep_work")
    assert (event.value, event.unit) == (25, "minutes")
    assert event.attributes == {"label": "writing"}
    assert result.state == {"cursor": "2026-12-01T09:25:00+01:00"}

    await make().pull(datetime(2026, 12, 1, tzinfo=UTC), result.state)
    assert route.calls.last.request.url.params["since"] == "2026-12-01T09:25:00+01:00"


@respx.mock
async def test_bad_token_is_an_auth_error_without_the_token() -> None:
    respx.get(f"{BASE}/api/sessions").mock(return_value=httpx.Response(401))
    with pytest.raises(ConnectorAuthError) as exc:
        await make().pull(None, {})
    assert TOKEN not in str(exc.value)


async def test_missing_config_is_a_config_error() -> None:
    connector = CONNECTOR(ConnectorSettings({"base_url": BASE}))
    with pytest.raises(ConnectorConfigError):
        await connector.pull(None, {})
```

Run it with `cd backend && uv run pytest tests/connectors/pomodoro`. Then `make env`, and the connector shows
up on the Connectors page and in `.env.example`. Good tests also cover pagination, the 90-day backfill bound,
429 handling, malformed responses and timezone edge cases; see `tests/connectors/github` and
`tests/connectors/wakatime`. Use time-machine (`@time_machine.travel(...)`) when "now" matters.

## A PUSH connector

Core checks the bearer token and the size limit, then hands you the raw request. Raise `PayloadError` for bad
input; the client gets HTTP 400 with your message.

```python
import hashlib
import json
from datetime import datetime

from statquest.contracts import Connector, ConnectorMode, Event, PayloadError, PushPayload


class ScaleConnector(Connector):
    id = "scale"
    display_name = "Smart scale"
    description = "Receive weigh-ins pushed by a smart scale bridge."
    modes = frozenset({ConnectorMode.PUSH})
    docs_url = "docs/connectors/scale.md"

    async def handle_push(self, payload: PushPayload) -> list[Event]:
        if payload.body is None:
            raise PayloadError("expected a JSON body")
        try:
            data = json.loads(payload.body)
            ts = datetime.fromisoformat(data["measured_at"])
            kg = float(data["weight_kg"])
        except (ValueError, KeyError, TypeError):
            raise PayloadError("expected {measured_at, weight_kg}") from None
        if ts.tzinfo is None:
            raise PayloadError("measured_at needs a UTC offset")
        digest = hashlib.sha256(f"{ts.isoformat()}|{kg}".encode()).hexdigest()[:32]
        return [
            Event(
                source=self.id,
                source_event_id=digest,  # same reading pushed twice -> same id -> one row
                kind="custom.weight",
                ts=ts,
                value=kg,
                unit="kg",
            )
        ]


CONNECTOR = ScaleConnector
```

Clients call `POST /api/v1/connectors/scale/push` with `Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN`.
For file uploads (`/import`), `payload.file_path` points at a temp file that core deletes afterwards: stream
it, enforce your own limits, and don't delete it yourself. Test `handle_push` directly with a
`PushPayload(content_type="application/json", headers={}, body=b"...")`.

## A STREAM connector

Run until `stop` is set, emit batches, and reconnect with backoff on transient errors. Core restarts the task
if it crashes, but a connector that handles its own reconnects recovers faster and logs less.

```python
import asyncio
import contextlib
from datetime import UTC, datetime

from statquest.contracts import ConfigField, Connector, ConnectorMode, EmitFn, Event


class LightMeterConnector(Connector):
    id = "lightmeter"
    display_name = "Light meter"
    description = "Stream desk illuminance from a local sensor."
    modes = frozenset({ConnectorMode.STREAM})
    config_fields = (ConfigField("device", "Sensor device path", example="/dev/ttyUSB0"),)

    async def stream(self, emit: EmitFn, stop: asyncio.Event) -> None:
        backoff = 1.0
        while not stop.is_set():
            try:
                lux = await self._read_sensor()  # your I/O here
                now = datetime.now(UTC)
                sample = Event(
                    source=self.id,
                    source_event_id=now.strftime("%Y-%m-%dT%H:%M"),  # one sample per minute
                    kind="custom.illuminance",
                    ts=now,
                    value=lux,
                    unit="lux",
                )
                await emit([sample])
                backoff = 1.0
                wait = 60.0
            except OSError:
                wait = backoff = min(backoff * 2, 300.0)  # reconnect with backoff
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=wait)

    async def _read_sensor(self) -> float:
        raise NotImplementedError


CONNECTOR = LightMeterConnector
```

Test it by passing a fake `emit` that records batches and sets `stop` after the first one. `mqtt` is the
real-world example: it batches per-minute averages and backs off on broker errors.

## Third-party packages

A connector can also live in its own Python package. Expose the class through the `statquest.connectors`
entry-point group and install the package into the same environment:

```toml
[project.entry-points."statquest.connectors"]
pomodoro = "statquest_pomodoro:PomodoroConnector"
```

Built-in connectors (folders) are what `.env.example` and the docs cover; entry-point connectors are discovered
at runtime only.

## Docs template (`docs/connectors/<id>.md`)

```markdown
# <Display name>

One paragraph: what it tracks, which metric kinds it produces (with units), and how often it syncs.

## Set up

1. Where to create the token or app (link), which scopes or permissions to grant (as few as possible).
2. Which `STATQUEST_<ID>_*` variables to put in `.env`. Mention `STATQUEST_CONNECTORS` if you use an allowlist.
3. Restart Statquest and press **Sync now** on the Connectors page.

## What gets stored

The kinds, attributes and identifiers written to the local database.

## Troubleshooting

What 401/403/429 and the common error messages mean, and how to recover (e.g. rerun an authorize helper).
```

## Checklist

- [ ] `backend/statquest/connectors/<id>/__init__.py` exports `CONNECTOR`; `id` equals the folder name.
- [ ] `display_name`, one-sentence `description`, `modes`, `config_fields`, `docs_url` set;
      `default_interval_minutes` for PULL (respect the upstream rate limits).
- [ ] Deterministic `source_event_id`; re-running `pull` with the returned `state` produces no duplicates.
- [ ] First pull backfills ≤ 90 days; cursors and ETags live in `state`.
- [ ] Canonical units for built-in kinds; tz-aware timestamps; `custom.<name>` for anything else.
- [ ] Every HTTP call has a timeout ≤ 30 s; 429 → `ConnectorError` with a retry hint.
- [ ] The right error classes; no secrets in logs, exceptions or `HealthStatus.message`.
- [ ] Size limits on untrusted input; `defusedxml` for XML; no `pickle` / `yaml.load` / `eval`.
- [ ] Tests in `backend/tests/connectors/<id>/` with `respx`; fake secrets contain `FAKE_`
      (e.g. `pomo_FAKE_TEST_TOKEN`); no network.
- [ ] `docs/connectors/<id>.md` written from the template, linked from the README connector table.
- [ ] `make env` run and `.env.example` committed.
- [ ] `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`,
      `make env-check` and `gitleaks detect --no-banner --redact` are green.
