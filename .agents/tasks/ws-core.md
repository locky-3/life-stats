# Brief: ws-core (backend core + API)

Read `.agents/tasks/_RULES.md` first. Branch: `feat/ws-core`.

## Goal
Write the backend runtime: settings, storage, connector registry, ingestion, scheduling, and the complete
`/api/v1` HTTP API from CONTRACTS.md §4, plus SPA static serving. The engine and connectors are built
in parallel by other teams, so build and test against **fakes** that implement the contract
(`Connector` subclasses and a fake `GameService`) inside your test dirs.

## Owned paths
`backend/statquest/core/**`, `backend/statquest/api/**` (NOT `api/schemas.py`), `backend/statquest/main.py`,
`backend/tests/core/**`, `backend/tests/api/**`.

## Deliverables
1. `core/settings.py`: pydantic-settings for every var in CONTRACTS §5 (`STATQUEST_` prefix, `.env` support).
   Resolve defaults (DB path from data dir, etc.). Rules seeding: if `rules_path` is missing, copy it from
   `default_rules_path`. If the default doesn't exist either (the engine isn't merged yet), log a warning and continue.
2. `core/storage.py`: a `Database` implementation (may subclass `SimpleDatabase`) that applies `schema.sql`
   on startup, plus repository functions: upsert events (batch `executemany`; attributes as JSON), connector_state
   get/update (incl. `events_total`), sync_runs create/finish/list, events page query (filters, `before` cursor,
   limit), delete manual event. Always hold `db.lock` via `connect()`.
3. `core/registry.py`: discover connectors (subpackages of `statquest.connectors` exposing `CONNECTOR`, plus the
   entry-point group `statquest.connectors`); skip broken packages with a logged error instead of crashing.
   Validate class attributes (id matches the folder, id pattern). Enablement rules per CONTRACTS §4 "Wiring",
   including demo mode `auto|true|false`. Build `ConnectorSettings` from env (field values, timezone, data_dir).
   Build `ConnectorInfo` (with `is_set` only, NEVER values; `push_url` for PUSH connectors; interval honouring
   `STATQUEST_<ID>_INTERVAL_MINUTES`). Must allow injecting a custom connector list (for tests).
4. `core/ingestion.py`: `run_pull(id, trigger)`, `ingest_push(id, payload)`, and a stream `emit`. Validate events
   (`source` must equal the connector id, otherwise reject the batch), upsert, update state/runs, and trigger a
   debounced recompute. Connector exceptions are caught and recorded. **Redact** every secret config value from
   error strings before storing/logging, and cap the stored error length at 500 chars.
5. `core/scheduler.py`: APScheduler `AsyncIOScheduler`: PULL jobs (no overlap per connector, `max_instances=1`,
   `coalesce`), STREAM tasks with restart and exponential backoff, recompute every 15 min and just after local
   midnight, startup sync for PULL connectors, a startup recompute, and a **debouncer** (coalesce to ≤ 1 recompute
   per 10 s, run in a worker thread so the event loop isn't blocked). Clean shutdown.
6. `api/`: routers for every endpoint in CONTRACTS §4 using the `schemas.py` models as `response_model`. Errors as
   `ErrorResponse`. Push: `Authorization: Bearer` checked with `hmac.compare_digest`; 503 when the token is unset;
   body limit 5 MB enforced while reading (not after). Import: stream multipart to a temp file in
   `data_dir/tmp` with the size limit enforced during streaming, always delete it afterwards. Map `PayloadError`
   to 400, `RulesValidationError` to 422, unknown stat (`KeyError`) to 404. Validate query params (date ranges, limits).
   Manual entries go through the `manual` connector's `handle_push` (JSON body = `ManualEntryIn`); if no
   `manual` connector is registered, return 503.
7. Static SPA: when `STATQUEST_STATIC_DIR` is set, serve its assets plus an `index.html` fallback for non-`/api` paths.
   It must be safe against path traversal.
8. `main.py`: `create_app(settings=None, *, connectors=None, game_service=None) -> FastAPI` (dependency
   injection for tests) and the module-level `app = create_app()` lazily/safely, plus `run()` using the
   host/port settings. The lifespan starts and stops the scheduler. The game service comes from
   `statquest.engine.service.create_game_service(...)`. If that raises `NotImplementedError` (engine not merged yet),
   fall back to a `NullGameService` whose game endpoints return 503 with a clear message, so the app still boots.
   Logging is configured from `STATQUEST_LOG_LEVEL`.
9. CORS: none by default (same-origin). Dev uses the Vite proxy.

## Tests (required)
Settings resolution; registry discovery (create a fake connector package in a tmp dir on `sys.path`, or monkeypatch)
and enablement matrix incl. demo modes; ingestion upsert idempotency, source mismatch, error redaction; debouncer;
stream supervisor restart; every API endpoint incl. auth failures, size limits, traversal attempts on static
serving, 503 fallback without engine, `ConnectorInfo` never containing secret values (assert the secret string is
absent from the response body).

## Definition of done
All deliverables, `_RULES.md` checks green, `uv run statquest` boots with no connectors and no engine and
`/api/v1/health` responds, report written.
