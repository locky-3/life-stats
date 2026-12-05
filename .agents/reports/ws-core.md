# ws-core implementation report

## Delivered

| Module | Behavior |
|---|---|
| `core/settings.py` | Loads `STATQUEST_` settings from the environment and `.env`. Resolves data paths, validates the time zone, and seeds a missing rules file when defaults are available. |
| `core/storage.py` | Initializes the frozen DuckDB schema. Persists batch upserts, pull cursors, counts, and run outcomes transactionally under the shared database lock. Provides filtered event pagination and manual event deletion. Marks interrupted runs on restart. |
| `core/registry.py` | Discovers built-in and entry-point connectors, validates metadata, resolves configuration and enablement, and exposes connector status without configuration values. |
| `core/ingestion.py` | Coordinates pull, push, and stream ingestion. Validates batches before writing, coalesces overlapping pull requests, and redacts and truncates connector failures before recording them. |
| `core/scheduler.py` and `core/game.py` | Run startup and periodic pulls, supervise streams with backoff, and run game recomputations in a worker thread. Scheduled recomputations run at startup, every 15 minutes, shortly after local midnight, and after ingestion. The debouncer spaces starts by at least 10 seconds. |
| `api/` and `main.py` | Implement all v1 routes and contracted errors, bearer authentication, bounded streaming push and import, and SPA file serving. The application factory supports test injection. If the engine is unavailable, the health and ingestion APIs can still run and game routes respond with HTTP 503. |

## Run and verify

Run these commands from the repository root.

```sh
cd backend
uv sync
uv run statquest
```

With the default bind settings, `GET http://127.0.0.1:8000/api/v1/health` reports runtime status.
Set `STATQUEST_STATIC_DIR` to the built SPA directory to enable static serving. Set
`STATQUEST_WEBHOOK_TOKEN` to enable authenticated push.

The default pytest suite uses temporary databases and fake connectors and game services. Its core and API
tests cover dotenv precedence, discovery, demo enablement, transactional recovery, pull coalescing, stream
restart, recompute timing, all API routes, and rejection and cleanup during streaming requests.

## Contract decisions and open items

- [Composite event cursor](../proposals/ws-core-event-cursor.md). Pagination uses the contract's exclusive
  timestamp cursor. If a page ends within a group of events with the same timestamp, the remaining events at
  that timestamp can be skipped. The proposal describes an opaque composite cursor for lossless pagination.
- [Demo enablement](../proposals/ws-core-demo-enablement.md). Auto mode ignores manual entry and treats a passive
  PUSH connector as configured for demo detection when it has resolved settings, appears on the explicit
  allowlist, or is the generic webhook with a token. This keeps demo available on a fresh install.
- PULL connectors that omit their default interval use 15 minutes. A valid per-connector environment override
  takes precedence. Event totals count stored rows, so duplicate upserts do not inflate them.
- Full integration with the real connector packages, game engine, and built SPA belongs to their integration
  phase. This branch was verified with the frozen interfaces, fakes, and the engine stub.

No dependencies were added.

## Final checks

```text
uv sync                         Resolved 96 packages in 3ms
                                Checked 96 packages in 2ms
uv run ruff check .             All checks passed!
uv run ruff format --check .    26 files already formatted
uv run mypy                     Success: no issues found in 21 source files
uv run pytest                   53 passed, 2 warnings in 2.19s
gitleaks detect --no-banner --redact
                                no leaks found
git diff --check main...HEAD    exit 0
```

The pytest warnings come from FastAPI's OpenTelemetry import and Starlette's HTTPX test client adapter.
The CLI smoke test booted with the unimplemented engine and no connector packages.
`GET /api/v1/health` returned HTTP 200 with `status: ok`.
A separate ASGI smoke test streamed a 1 GiB multipart file into a fake connector, verified its exact
size on disk, returned HTTP 200, and verified the temporary file was removed.

## Fix round 1

- Storage stages events in 1,000-row chunks, keeps the final input per event identity, and
  performs one set-based upsert in the same transaction as the sync run and connector state.
  A local 20,000-event benchmark took 0.108 s for the insert and 0.095 s for the update.
- The API blocks cross-site POST, PUT, and DELETE requests using the browser's fetch-site and
  origin headers. Requests without those headers remain supported. Push retains bearer
  authentication and is exempt from the origin check.
- Decision 0003 adds lossless event pagination through timestamp ties using `next_cursor`.
  `before` remains an exclusive timestamp filter and `next_before` is still returned.
  Demo auto-mode follows the real-source definition in §4, including passive PUSH connectors.
- Startup and post-ingestion recomputes use the debouncer's worker thread. The manual
  recompute uses FastAPI's worker pool. A test exercises all three paths with a game service
  that opens an independent DuckDB connection with a different configuration, as dbt can.
- Startup removes leftover import files, upload names are reduced to basenames of at most
  255 characters, and invalid stream batches are recorded without reconnecting the stream.
  The debouncer logs exception types while keeping exception messages private.

No dependencies or proposals were added in this round. The CLI smoke test returned HTTP 200
for health, an empty connector list, and HTTP 503 for the character endpoint with the engine stub.

```text
uv sync --locked                Resolved and checked 96 packages
uv run ruff check .             E501 in statquest/api/schemas.py:215 (112 > 110)
uv run ruff format --check .    1 file would be reformatted, 25 files already formatted
Ruff lint and format on ws-core paths
                                All checks passed! 13 files already formatted
uv run mypy                     Success: no issues found in 21 source files
uv run pytest                   86 passed, 2 warnings in 3.73s
gitleaks detect --no-banner --redact
                                no leaks found
git diff --check main...HEAD    exit 0
```

Decision 0006 on `main` introduced the sole repo-wide lint and format failure in the
shared API schema. The branch includes that commit and keeps the contract files identical
to `main`. Both review xfails now run as passing tests. The two pytest warnings are the
same dependency deprecations noted above.
