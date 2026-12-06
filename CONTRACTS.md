# Statquest contracts

This document plus the contract files it names are the **single source of truth** that lets
workstreams build in parallel. Contract files are owned by the orchestrator. Builders never edit them:
write `.agents/proposals/<ws>-<topic>.md` and keep working against the current contract.

| Contract file | What it pins |
|---|---|
| `CONTRACTS.md` | everything below |
| `backend/statquest/contracts.py` | `Event`, `METRIC_KINDS`, `Connector` ABC, `Database`, `GameService` |
| `backend/statquest/schema.sql` | raw DuckDB tables |
| `backend/statquest/api/schemas.py` | API request/response models |
| `frontend/src/api/types.ts` | TS mirror of `schemas.py` |
| `backend/statquest/engine/service.py` | signature of `create_game_service` (body owned by ws-engine) |
| `backend/tests/conftest.py`, `backend/tests/test_contracts.py` | shared fixtures, contract tests |

---

## 1. Architecture and data flow

```
 connectors (pull / push / stream)          ┌──────────── engine ────────────┐
   │  list[Event]                            │                                │
   ▼                                         │  dbt-duckdb:                    │
 core.ingestion ──upsert──▶ raw_events ──────┼─▶ stg_events ─▶ daily_metrics   │
   ▲        (DuckDB, schema.sql)             │  python rules engine (rules.yaml)│
   │                                         │   ─▶ game_* tables             │
 core.scheduler (APScheduler)                └──────────────┬─────────────────┘
   │ triggers pulls + debounced recompute()                 │ GameService
   ▼                                                        ▼
 FastAPI /api/v1  ◀─────────────── React SPA (served as static files by FastAPI)
```

* **Connectors** never touch the DB; they return or emit `Event`s.
* **Core** is the only writer of `raw_events`, `connector_state` and `sync_runs`.
* **Engine** reads `raw_events` (as a dbt source) and owns every other table. It recomputes
  everything from scratch on each `recompute()`, so the computation is deterministic and needs no migrations.
* **API** reads game data only through the `GameService` protocol; it never queries engine tables directly.
* One process and one DuckDB file. `Database.lock` (an `RLock`) serialises every connection;
  the engine runs dbt **in-process** (`dbt.cli.main.dbtRunner`) while holding the lock.

## 2. Connector interface

Defined in `backend/statquest/contracts.py`. Summary:

```python
class Connector(ABC):
    id: ClassVar[str]                          # ^[a-z][a-z0-9_]{1,31}$, same as folder name
    display_name: ClassVar[str]
    description: ClassVar[str]
    modes: ClassVar[frozenset[ConnectorMode]]  # PULL | PUSH | STREAM (any combination)
    config_fields: ClassVar[tuple[ConfigField, ...]] = ()
    default_interval_minutes: ClassVar[int | None] = None
    docs_url: ClassVar[str | None] = None      # "docs/connectors/<id>.md"

    def __init__(self, settings: ConnectorSettings) -> None
    async def pull(self, since: datetime | None, state: dict) -> PullResult      # PULL
    async def handle_push(self, payload: PushPayload) -> list[Event]             # PUSH
    async def stream(self, emit: EmitFn, stop: asyncio.Event) -> None            # STREAM
    async def check(self) -> HealthStatus
```

**Packaging.** A connector is one folder, `backend/statquest/connectors/<id>/`, whose `__init__.py`
exports `CONNECTOR = <Class>`. Tests go in `backend/tests/connectors/<id>/`, docs in
`docs/connectors/<id>.md`. Core discovers connectors by iterating the subpackages of
`statquest.connectors` (`pkgutil.iter_modules`), plus the `statquest.connectors` entry-point group
for third-party packages.

**Config.** Each `ConfigField(name=...)` maps to the env var `STATQUEST_<ID>_<NAME>` (upper case).
Secrets come **only** from the environment (`.env`). They are never logged, returned by the
API, or included in exception messages.

**Rules for connectors:**
1. `source_event_id` is deterministic (upstream id or a hash of stable fields), so re-syncs are idempotent.
2. `pull(since=None)` backfills at most 90 days. Use `state` for cursors/ETags. Respect rate limits
   (HTTP 429 → raise `ConnectorError` with a retry hint; core retries next interval).
3. HTTP via `httpx.AsyncClient` with timeouts (≤ 30 s). Tests use `respx`, **never the network**.
4. Errors: raise `ConnectorAuthError` / `ConnectorConfigError` / `PayloadError` / `ConnectorError`.
5. Parsing untrusted input: XML via `defusedxml` (or `xml.etree.ElementTree.iterparse` on a
   `defusedxml`-guarded parser), never `pickle`/`yaml.load`/`eval`. Enforce size limits.
6. Timestamps tz-aware. If upstream gives local times without an offset, use `settings.timezone`.

### Connector catalogue (initial)

| id | modes | notes |
|---|---|---|
| `mock` | PULL | Demo data. First pull backfills 90 days for every metric kind of §3.1 (deterministic, seeded RNG), later pulls add "today so far". No config. Must produce at least one buff and one debuff in the default rules (e.g. a short-sleep night in the last 3 days). |
| `manual` | PUSH | Used by `POST /manual-entries`; body = `ManualEntryIn` JSON. `source_event_id` = uuid4. `note` is stored in `attributes.note`. Always enabled. |
| `webhook` | PUSH | Generic JSON: `{"events":[{kind,value,unit?,ts?,end_ts?,id?,attributes?}]}` or a single object. Optional `id` gives a dedupe key. |
| `github` | PULL | commits + PR events for `STATQUEST_GITHUB_USERNAME` using a token. |
| `wakatime` | PULL | daily `coding_time` per language/project. |
| `spotify` | PULL | recently-played → `music_listen`; OAuth refresh-token flow plus a helper `python -m statquest.connectors.spotify.authorize`. |
| `strava` | PULL | activities → `workout` (+ `distance`, `active_energy`); OAuth refresh token plus a helper. |
| `apple_health` | PUSH | (a) `export.zip`/`export.xml` upload via `/import` (streaming parse, files of 1 GB or more must work); (b) JSON from iOS Shortcuts via `/push`. Maps steps, sleep, workouts, HR, HRV, energy, distance, screen time if present. |
| `mqtt` | STREAM | subscribes to topics → env sensors (`co2`, `temperature`, `humidity`). Topic→kind mapping via config; payload is a plain number or a JSON object. |

### Apple Health export and Shortcuts

- Export uploads accept optional `since` and `until` timestamps with offsets. The lower bound is
  exclusive and the upper bound is inclusive. Compare each sample's end for sleep segments and
  workouts, and its start for steps and other records. Apply the filter before building hourly
  totals or merging sleep segments. A sample at the cutover goes to the export when Shortcuts uses
  a strict **is after** filter at that same instant. Samples are kept whole on the side selected by
  their anchor.
- Export uploads also accept optional `kinds=a,b`, using the same built-in metric kinds and
  validation as range deletion. The kind and time filters apply together. Uploading with
  `kinds` leaves stored rows of other kinds untouched, including hourly totals at the cutover.
- Range deletion selects stored Apple Health rows by their daily metric day in
  `STATQUEST_TIMEZONE`. Sleep uses the event's wake-up day, falling back to its start day if the
  end is absent. Workouts and all other current Apple Health kinds use their start day.
  `origin=shortcuts` matches single-sample and aggregate Shortcuts identities, including existing
  rows. `origin=export` selects export rows. The default `origin=all` selects both.
- An upload upserts rows from the requested window. An emitted hourly bucket replaces the
  stored bucket for that record type and hour (a bound can make it a partial total); hours with
  no emitted bucket keep their stored total. An altered sleep session can have a different
  identity. There is no guided delete-and-reimport overlap repair (decision 0017): a range
  delete removes every matching row, including export-only data and rows that arrived after an
  earlier identical call.

## 3. Data

### 3.1 Normalized event and metric kinds

`Event` (pydantic, frozen): `source, source_event_id, kind, ts, end_ts?, value: float, unit, attributes: dict[str, str|int|float|bool|None]`.

| kind | unit | day anchor | kind | unit | day anchor |
|---|---|---|---|---|---|
| steps | count | start | screen_time | minutes | start |
| workout | minutes | start | deep_work | minutes | start |
| distance | meters | start | music_listen | minutes | start |
| active_energy | kcal | start | co2 | ppm | start |
| sleep | minutes | **end** | temperature | celsius | start |
| resting_hr | bpm | start | humidity | percent | start |
| hrv | ms | start | mood | score (1–5) | start |
| commit | count | start | learning | minutes | start |
| pull_request | count | start | coding_time | minutes | start |

Plus `custom.<name>` (`^custom\.[a-z0-9][a-z0-9_]{0,62}$`) with any unit.
**Day of an event** = local calendar date (in `STATQUEST_TIMEZONE`) of `ts`, or of `end_ts` when the
anchor is `end` and `end_ts` is set. A night's sleep therefore counts toward the day you wake up.

### 3.2 Raw DuckDB schema (`schema.sql`)

`raw_events(source, source_event_id, kind, ts, end_ts, value, unit, attributes JSON, ingested_at)`,
PK `(source, source_event_id)`; upsert = `INSERT … ON CONFLICT DO UPDATE`.
`connector_state(connector_id PK, state JSON, last_sync_at, last_status, last_error, events_total)`.
`sync_runs(id, connector_id, trigger, started_at, finished_at, status, events_ingested, error)`.

### 3.3 Engine tables (owned by ws-engine; informative, not a contract)

dbt models `stg_events` (view; adds `day`) and `daily_metrics(day, kind, unit, sum, avg, min, max, count)`.
Engine-written tables are prefixed `game_` (e.g. `game_stat_daily`, `game_xp_ledger`, `game_buffs_daily`,
`game_quests_daily`, `game_achievements`). No other workstream reads them.

## 4. HTTP API — base path `/api/v1`, JSON, models in `api/schemas.py`

| Method & path | Request | Response | Notes |
|---|---|---|---|
| GET `/health` | – | `Health` | |
| GET `/metric-kinds` | – | `list[MetricKindInfo]` | |
| GET `/character` | `?day=` | `Character` | `day` defaults to today (configured tz) |
| GET `/stats/{stat_id}/breakdown` | `?day=` | `StatBreakdown` | 404 unknown stat |
| GET `/history` | `?start=&end=` | `list[HistoryDay]` | default last 30 days; max 366 days |
| GET `/metrics/daily` | `?start=&end=&kinds=a,b&source=` | `list[DailyMetric]` | Optional source filter, see §11 |
| GET `/quests` | `?day=` | `list[Quest]` | |
| GET `/achievements` | – | `list[Achievement]` | |
| GET `/buffs` | `?day=` | `list[Buff]` | |
| GET `/events` | `?source=&kind=&before=&cursor=&limit=` (≤500, default 100) | `EventsPage` | newest first, ordered by `(ts, source, source_event_id)` desc; page with `cursor=next_cursor` (opaque, lossless); `before` = exclusive ts filter |
| DELETE `/events/{source}/{source_event_id}` | – | 204 | only `source == "manual"`, else 403 |
| POST `/manual-entries` | `ManualEntryIn` | `EventOut` (201) | 422 on bad kind/unit |
| GET `/connectors` | – | `list[ConnectorInfo]` | never returns secret values |
| GET `/connectors/github/profile` | – | `GitHubProfile` | Profile, visible repositories and contribution calendar, see §11 |
| GET `/connectors/github/avatar/{avatar_id}` | Positive signed 64-bit decimal ID | Image bytes | Media types and size limit in §11 |
| POST `/connectors/{id}/sync` | – | `SyncAccepted` (202) | 409 if not enabled or not PULL |
| GET `/connectors/{id}/runs` | `?limit=` (≤100, default 20) | `list[SyncRun]` | |
| POST `/connectors/{id}/push` | raw body (≤ 5 MB) | `PushAccepted` | **requires** `Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN` (constant-time compare); 503 if token unset; 401 bad token; 400 `PayloadError` |
| POST `/connectors/{id}/import` | multipart `file` (≤ `STATQUEST_MAX_UPLOAD_MB`, default 2048), optional `since`, `until` and `kinds=a,b` for Apple Health | `PushAccepted` | streamed to a temp file → `PushPayload(file_path=…)`, temp file deleted afterwards. 422 for invalid or unsupported filters |
| DELETE `/connectors/apple_health/events` | `?start=YYYY-MM-DD&end=YYYY-MM-DD[&kinds=a,b][&origin=export\|shortcuts\|all]` | `{"deleted": n}` | 1–3660 inclusive local days; 422 for reversed or oversized ranges, invalid dates, unknown metric kinds or invalid origin; uses the push bearer token (401/503) and the UI write origin guard |
| POST `/recompute` | – | `RecomputeResult` | synchronous |
| GET `/rules` | – | `RulesDoc` | |
| POST `/rules/validate` | `RulesIn` | `RulesValidation` | |
| PUT `/rules` | `RulesIn` | `RulesValidation` | 422 with errors if invalid; on success saves + recomputes |

Errors use `ErrorResponse {detail, errors[]}`. Everything else, including `/`, is the SPA from
`STATQUEST_STATIC_DIR` (with an `index.html` fallback for client-side routes) when that dir exists.
Compose binds to `127.0.0.1` by default. UI writes use the browser origin guard. Connector pushes
require `Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN`. Apple Health range deletion requires
the same token and stays behind the UI write origin guard. The public push proxy only forwards push POSTs.

For Apple Health imports, `since` and `until` are ISO-8601 timestamps with UTC `Z` or a numeric
offset. When both are present, `since` must be earlier than `until`. Encode `+` in a URL offset
as `%2B`. See §2 for which sample timestamps are compared.

For Apple Health imports and range deletion, omit `kinds` to select every kind or pass
a comma-separated list of built-in metric kinds from §3.1. Whitespace around each name is
trimmed. Unknown kinds and empty entries return 422, and the detail names each rejected
entry and lists the allowed kinds. Range deletion accepts every built-in kind, because
Shortcuts uploads can store any of them. An export import whose `kinds` contains no kind the
export importer produces (`steps`, `distance`, `active_energy`, `resting_hr`, `hrv`,
`workout`, `sleep`), such as `kinds=mood`, returns 422 naming the unsupported kinds. A mixed
list with at least one supported kind is accepted and the other kinds are ignored
(decision 0016).

A successful deletion updates the Apple Health event total and requests a debounced recompute
when rows are removed.
A repeat with no matching rows returns `{"deleted": 0}`.

### Wiring (core)
* Ingest: validate → upsert → update `connector_state` / `sync_runs` → schedule a **debounced
  recompute** (coalesced, ≤ 1 per 10 s).
* Scheduler: every enabled PULL connector at its `default_interval_minutes` (overridable through
  `STATQUEST_<ID>_INTERVAL_MINUTES`), STREAM connectors as long-running tasks with restart-on-crash,
  recompute every 15 min and just after local midnight, plus a startup sync and recompute.
* Enablement: `manual` is always enabled. **Demo mode** (`STATQUEST_DEMO=auto|true|false`, default `auto`)
  enables `mock`. In `auto`, demo is on unless a *real source* is configured. A real source is any configured
  PULL/STREAM connector other than `mock`, or a PUSH connector (other than `manual`) that has resolved settings,
  is named in `STATQUEST_CONNECTORS`, or is `webhook` with `STATQUEST_WEBHOOK_TOKEN` set (decision 0003). Otherwise a connector is enabled when it is
  configured and (when `STATQUEST_CONNECTORS` is set) listed in that comma-separated allowlist.
* Demo cleanup (decision 0012): at startup, when demo mode resolves to **off** and `raw_events` holds rows with
  `source = 'mock'`, core deletes them, the `mock` row in `connector_state` and the `mock` rows in `sync_runs` (so re-enabling
  demo later starts with a fresh 90-day first sync), logs one INFO
  line with the count, and schedules a recompute. With demo on, nothing is deleted.

## 5. Settings (env vars, all read by `statquest.core.settings`)

| var | default | |
|---|---|---|
| `STATQUEST_DATA_DIR` | `./data` | DuckDB file, temp uploads |
| `STATQUEST_DB_PATH` | `$DATA_DIR/statquest.duckdb` | |
| `STATQUEST_RULES_PATH` | `$DATA_DIR/rules.yaml` | seeded from `STATQUEST_DEFAULT_RULES_PATH` if missing |
| `STATQUEST_DEFAULT_RULES_PATH` | `<repo>/config/rules.yaml` | shipped defaults |
| `STATQUEST_TIMEZONE` | `UTC` | IANA name |
| `STATQUEST_DEMO` | `auto` | `auto`/`true`/`false` |
| `STATQUEST_CONNECTORS` | (empty = all configured) | allowlist |
| `STATQUEST_WEBHOOK_TOKEN` | (unset = push disabled) | |
| `STATQUEST_CHARACTER_NAME` | from rules | |
| `STATQUEST_HOST` / `STATQUEST_PORT` | `127.0.0.1` / `8000` | container: `0.0.0.0:8080` |
| `STATQUEST_STATIC_DIR` | (unset) | built SPA |
| `STATQUEST_MAX_UPLOAD_MB` | `2048` | |
| `STATQUEST_LOG_LEVEL` | `INFO` | |
| `STATQUEST_<CONNECTOR>_<FIELD>` | | per connector, see each `config_fields` |

## 6. Engine contract

`statquest.engine.service.create_game_service(db: Database, rules_path: Path, timezone: str,
character_name: str | None = None) -> GameService`, where `GameService` is the protocol in `contracts.py`.
`recompute()` must run in < 10 s for 1 year of demo data on a laptop.

## 7. Rules YAML (`config/rules.yaml`, schema version 1)

Validated strictly (unknown keys are errors, with messages like `stats[2].inputs[0].target: must be > 0`).
**No code execution**: the YAML is loaded with `yaml.safe_load`, and conditions are the structured objects below,
never expression strings.

```yaml
version: 1
character:
  name: Adventurer                    # STATQUEST_CHARACTER_NAME overrides
  titles:                             # first match from the top wins
    - {min_level: 20, top_stat: INT, title: "Archmage of Code"}
    - {min_level: 1, title: "Novice"}
leveling:                             # XP to go from level n to n+1 = round(base_xp * growth^(n-1))
  base_xp: 100
  growth: 1.15
  stat_base_xp: 50                    # same formula for per-stat levels
  stat_growth: 1.12
stats:
  - id: STR                           # ^[A-Z][A-Z0-9_]{1,15}$
    name: Strength
    description: Training and steps
    icon: "💪"
    color: "#ef4444"
    window_days: 7                    # value = mean of daily scores over the window (days with data only)
    inputs:
      - metric: steps                 # metric kind
        field: sum                    # sum|avg|min|max|count   (default sum)
        target: 10000                 # > 0
        weight: 0.6                   # > 0; weights are normalised per stat
        direction: higher_is_better   # higher_is_better: min(raw/target, 1)
                                      # lower_is_better: 1 if raw<=target else target/raw
        missing: zero                 # zero (score 0) | skip (input ignored that day)
xp:
  - id: steps_xp
    metric: steps
    field: sum
    per: 1000                         # every full `per` units ...
    xp: 5                             # ... grants `xp`
    stat: STR                         # optional: also grants the same amount as stat XP
    daily_cap: 100                    # optional
buffs:
  - id: sleep_deprived
    name: Sleep Deprived
    kind: debuff                      # buff|debuff
    icon: "😵"
    description: Under 6h of sleep last night
    when: {metric: sleep, op: "<", value: 360}
    effects: [{stat: INT, multiplier: 0.8}, {stat: FOCUS, multiplier: 0.9}]
    reason: "Slept {value_hm} (< 6h)" # placeholders: {value} {value_hm} {target} {target_hm} {metric}
quests:                               # daily quests
  - id: walk_8k
    title: Walk 8,000 steps
    description: Get moving
    stat: STR                         # optional
    metric: steps
    field: sum
    op: ">="
    target: 8000
    xp: 50
    weekdays: [mon, tue, wed, thu, fri, sat, sun]   # optional, default all
streaks:
  - id: well_rested
    name: Well Rested
    when: {metric: sleep, op: ">=", value: 420}
achievements:
  - id: first_commit
    title: Hello, World
    description: Make your first tracked commit
    icon: "🎉"
    xp: 100                           # optional
    criterion: {total: {metric: commit, field: sum, gte: 1}}
    # other criterion forms:
    #   {streak: {id: well_rested, gte: 7}}   best streak
    #   {level: {gte: 10}}                    character level
    #   {stat: {id: INT, gte: 80}}            stat value on any day
    #   {days: {when: <Condition>, gte: 30}}  number of days the condition held
```

**Condition** = `Comparison | {all: [Condition…]} | {any: [Condition…]} | {not: Condition}`.
**Comparison** = `{metric, field?: sum|avg|min|max|count (default sum), op: < <= > >= == !=, value: number,
offset_days?: int ≥ 0 (default 0, i.e. same day; 1 = previous day), missing?: bool (result when there is
no data; default false)}`.

**Per-day evaluation order** (ascending days): daily metrics → XP rules → quests (completion grants XP)
→ buffs → stats (base from window, × product of active buff multipliers, clamped 0..100) → streaks
→ achievements (grant XP once, on the unlock day) → character level/title.
Default stats: STR (steps, workout), VIT (sleep, resting_hr lower-is-better, hrv), INT (coding_time,
commit, pull_request, learning), FOCUS (deep_work, screen_time lower-is-better), ENV (co2 avg lower-is-better,
`missing: skip`; humidity/temperature optional).

### 7.1 Evaluation semantics (decision 0004)

1. **Extra reason placeholder `{target_hm}`** (a superset of the current list): the comparison's
   `value` formatted as hours/minutes ("6h"), so reasons can read "Slept 5h 10m (< 6h)".
   Unknown placeholders are validation errors (`buffs[i].reason: unknown placeholder {x}`).
   The placeholders come from the **first comparison** of `when` (depth-first). Without `reason`,
   an automatic one is generated, e.g. "Sleep 5h 10m < 6h".
2. **"Day with data" for a stat** = a day on which at least one of its inputs has a daily metric.
   Window means use only those days. Within a day with data, a missing `missing: zero` input scores 0,
   and a missing `missing: skip` input is dropped and the remaining weights are renormalised.
3. **Quests** need data to complete: a quest whose metric has no data that day is not completed,
   even for `<`/`<=` targets. `progress` is then 0. Quests not scheduled that weekday are not listed.
4. **Streaks:** `current` = consecutive days up to and including **yesterday** (relative to the requested
   day); `active_today` = the condition holds on the requested day; `best` includes the requested day's run.
   The `streak` achievement criterion uses `best`.
5. **Achievements:** `total` = cumulative sum of the daily `field` value; `stat` = the stat's value on any
   day so far; `level` is evaluated after the day's XP rules and quests, and the check is repeated
   until nothing changes, so achievement XP can unlock a level achievement on the same day.
   `progress` = current/goal clamped to 0..1 (1 once unlocked).
6. **Titles:** `top_stat` matches when that stat's value equals the day's highest stat value (ties match)
   and that value is > 0. If no title matches, the title is "Novice".
7. **delta_7d** uses 0 for days before tracking started.
8. **Day range:** from the first day with data through `max(today, last day with data)`. Data dated more
   than 31 days after today (bad device clocks) is ignored.
9. **XP rules:** `floor(value / per) * xp` (negative values give 0), then `daily_cap`. The floor uses a fixed
   absolute epsilon on the quotient: `floor(value / per + 1e-9)` (decision 0011, amended) — so float sums like
   0.7 + 0.1 with `per: 0.1` give 8, while 99,999,999.99995 / 1 still gives 99,999,999.
   **Numeric range (decision 0011):** `per` ≥ 1e-6; XP per rule per day ≤ 10^12 (larger results are clamped);
   level ≤ 1000 (a character at the cap shows level 1000 with `xp_into_level` = 0 and `xp_for_next_level` = 0);
   per-level cost is `round(base_xp * growth^(n-1))` computed exactly while ≤ 10^15, clamped above. These
   limits are documented in the rules cookbook; results inside them follow the formulas exactly.
10. **Comparisons** `==`, `<=`, `>=` tolerate float noise (relative 1e-9); `!=` is exactly `not ==` (same
    tolerance); `<`, `>` are strict.
11. **Validation limits:** text ≤ 200 KB, nesting ≤ 24 levels (after alias expansion), ≤ 50,000 nodes after
    alias expansion, no recursive aliases, no duplicate keys, list caps per section (e.g. ≤ 32 stats).

12. **Incomplete current day** (decision 0005): for the current local day only, a stat input without data yet is
    treated as `missing: skip`, whatever is configured, and if none of a stat's inputs has data yet, today is left out of
    that stat's window (its value is the window over the previous days). Past days use the configured `missing`.

## 8. Frontend contract

* Talks only to `/api/v1` using `frontend/src/api/types.ts`. In dev, Vite proxies `/api` → `http://127.0.0.1:8000`.
  Without a backend, a mock API layer (MSW or fixtures) serves realistic data (`VITE_MOCK_API=1`).
* Routes: `/` character sheet, `/stats/:statId` breakdown, `/history`, `/quests`, `/connectors`
  (status, sync button, push URL, Apple Health upload, manual entry form), `/rules` (YAML editor with validate/save).
* `data-testid`s used by Playwright (stable, do not rename): `character-name`, `character-level`,
  `xp-bar`, `stat-card-<STAT_ID>`, `stat-value-<STAT_ID>`, `buff-<id>`, `quest-<id>`,
  `achievement-<id>`, `connector-<id>`, `connector-sync-<id>`, `manual-entry-form`, `manual-entry-submit`,
  `rules-editor`, `rules-save`, `history-chart`, `nav-<route>` (sheet, history, quests, connectors, rules),
  `demo-badge`.

## 9. Folder ownership

| Path | Owner |
|---|---|
| contract files listed at top, `.agents/**` (except below), `docs/ADR/**`, `backend/statquest/__init__.py`, `backend/statquest/connectors/__init__.py`, `backend/.python-version`, `LICENSE`, `.gitignore` | orchestrator |
| `backend/statquest/core/**`, `backend/statquest/api/**` (except `schemas.py`), `backend/statquest/main.py`, `backend/tests/core/**`, `backend/tests/api/**` | ws-core |
| `backend/statquest/connectors/{mock,manual,webhook,github,wakatime}/**`, `backend/tests/connectors/{same}/**`, `docs/connectors/{same}.md` | ws-connectors-a |
| `backend/statquest/connectors/{spotify,strava,apple_health,mqtt}/**`, `backend/tests/connectors/{same}/**`, `docs/connectors/{same}.md` | ws-connectors-b |
| `backend/statquest/engine/**` (keep `create_game_service` signature), `backend/dbt/**`, `config/rules.yaml`, `backend/tests/engine/**` | ws-engine |
| `frontend/**` (except `src/api/types.ts`) | ws-frontend |
| `docker-compose.yml`, `Dockerfile`, `.dockerignore`, `.github/**`, `.env.example`, `.gitleaks.toml`, `README.md`, `CONNECTORS.md`, `docs/**` (except ADR and connectors), `scripts/**`, `e2e/**`, `Makefile` | ws-devops-docs |
| `.agents/reports/<ws>.md`, `.agents/proposals/<ws>-*.md` | that ws |
| `backend/pyproject.toml`, `backend/uv.lock` | shared, **add-only**: a ws may add dependencies; the orchestrator resolves lock conflicts at merge |

## 10. Commands (definition of green)

```bash
cd backend  && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
cd frontend && npm ci && npm run lint && npm run typecheck && npm test -- --run && npm run build
gitleaks detect --no-banner --redact      # from repo root
```

## 11. Desktop reads (macOS client)

These GET endpoints use the `/api/v1` base path. Errors use the shared JSON shape
`{"detail":"message","errors":[]}`. The `errors` array may contain validation messages.
Unexpected server failures return 500.

### GET `/api/v1/metrics/daily`

All query parameters are optional.

| Parameter | Meaning |
|---|---|
| `start` | First local day, inclusive, in `YYYY-MM-DD` format. Defaults to 29 days before `end`. |
| `end` | Last local day, inclusive, in `YYYY-MM-DD` format. Defaults to today in `STATQUEST_TIMEZONE`. |
| `kinds` | Comma-separated metric kind IDs from §3.1, including valid `custom.*` IDs. Defaults to all kinds. |
| `source` | Raw event source ID matching `^[a-z][a-z0-9_]{1,31}$`, for example `apple_health`. Omit to use the existing dashboard aggregates across sources. |

With `source`, the server reads raw events for that source. The local date uses `ts` for start-anchored
metrics and `end_ts` for end-anchored metrics when present. Sleep with an end time therefore counts on
the local wake-up day. For end-anchored metrics without an end time, the date uses `ts`.

A 200 response contains one row per day and kind, ordered by day and then kind. The four aggregate
values are JSON numbers and `count` is an integer. A range with no matching events returns `[]`,
including for a valid source ID with no stored events. Missing days and kinds are omitted.

```json
[
  {"day":"2026-12-05","kind":"sleep","unit":"minutes","sum":420,"avg":420,"min":420,"max":420,"count":1}
]
```

422 indicates an invalid date, kind or source ID, a reversed range, or a range longer than 366
calendar days. 503 can occur when `source` is omitted and the dashboard engine is unavailable.

### GET `/api/v1/connectors/github/profile`

No parameters. The server queries GitHub GraphQL for the configured username using the server's
credential. A 200 response contains the profile, up to 24 visible repositories owned by the account in
descending push order, and the flattened GitHub contribution calendar for GitHub's default time range.
The calendar dates come from GitHub. `name`, `avatar_id` and `total_contributions` can be null.
`repositories` and `days` are always arrays and can be empty. `avatar_id` is a positive signed 64-bit
integer when present. `total_contributions` and each day's `count` are nonnegative integers.

`partial` is `true` when GitHub reports GraphQL errors alongside a usable user profile. The server
returns the available fields, with unavailable contribution data represented by `total_contributions: null`
and `days: []`. Unavailable repositories are omitted from the array. Optional fields can also be absent
when GitHub reports no GraphQL errors, in which case `partial` is `false`.

```json
{
  "login":"tester",
  "name":"Test Profile",
  "avatar_id":42,
  "repositories":[{"name":"tester/project","private":false}],
  "total_contributions":2,
  "days":[{"day":"2026-12-01","count":2}],
  "partial":false
}
```

409 indicates missing or invalid configuration or a disabled GitHub connector. 502 indicates an
upstream HTTP or network failure, a 10-second request deadline, or a response without a usable user
profile. Error details contain a server message. The profile read leaves event sync and its run history
independent and makes no avatar request.

### GET `/api/v1/connectors/github/avatar/{avatar_id}`

Pass the profile's `avatar_id` as a positive signed 64-bit integer written in ASCII decimal digits,
without a sign or leading zeros. The server fetches the 128-pixel GitHub avatar from
`avatars.githubusercontent.com` without credentials when the client calls this endpoint. A 200
response contains raw image bytes, capped at 256 KiB, with `Content-Type` set to
`image/png`, `image/jpeg`, `image/webp` or `image/gif`. The response has
`Cache-Control: private, max-age=3600` and `X-Content-Type-Options: nosniff`.

422 indicates an invalid `avatar_id`. 409 indicates a missing or disabled GitHub connector. 502
indicates an upstream HTTP or network failure, a 5-second request deadline, unsupported media type
or content encoding, or an empty or oversized image.
