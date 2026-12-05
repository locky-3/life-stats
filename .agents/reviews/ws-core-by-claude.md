# Review: ws-core by claude (Claude Opus 5.5)

Reviewed head: `feat/ws-core` @ `231ac23`. Review branch: `review/ws-core-claude`.
Decision 0003 (composite event cursor and demo auto mode) is already accepted and assigned to the fix round, so this
review doesn't repeat it.

## Summary

The branch is solid overall. The ownership is clean, every brief deliverable is present, and the security-sensitive
paths are done right: push auth, streaming size limits, traversal-safe SPA serving, redaction, and no secret values in
`/connectors`. DB access from async code is consistently offloaded to threads, so a recompute that holds `db.lock`
never blocks the event loop. Shutdown is orderly and the app boots with no engine and no connectors.

I found two real defects. Both are reproduced by `xfail(strict=True)` tests on this branch.

1. **Batch upserts run row by row** at about 1k rows/s while they hold the global DB lock. The real `mock` 90-day
   backfill (16,435 events, taken from `feat/ws-connectors-a`) takes about **20 s**, so every DB-backed request on a
   fresh demo install waits behind it. An Apple Health import of 1 GB or more, which the contract requires to work,
   would hold the lock for hours.
2. **A cross-site request can write to the database through the import endpoint.** `POST /connectors/{id}/import` takes
   `multipart/form-data`, which is a CORS "simple" request, so any web page the user visits can inject a crafted import
   into a local instance without a preflight. The JSON endpoints are not affected because FastAPI rejects `text/plain`
   bodies (verified).

## Check results (run by me on `231ac23`)

```text
uv sync                         ok (96 packages)
uv run ruff check .             All checks passed!
uv run ruff format --check .    26 files already formatted
uv run mypy                     Success: no issues found in 21 source files
uv run pytest                   53 passed, 2 warnings
gitleaks detect --no-banner --redact   no leaks found (20 commits scanned)
```

After my test-only commit `32c056f`, the suite reports `55 passed, 2 xfailed`, and ruff, format and mypy stay green.

I also ran a runtime smoke test. With an empty data dir, `uv run statquest` booted with the engine stub and no
connector packages. `GET /api/v1/health` returned 200 with `demo_mode: false`, `/connectors` returned `[]`, and
`/character` returned 503. The server then shut down cleanly: the scheduler paused and shut down with no stray tasks.

## Ownership

`git diff --stat main...feat/ws-core` shows only `backend/statquest/{core,api}/**` (not `schemas.py`), `main.py`,
`backend/tests/{core,api}/**`, the ws-core report and the ws-core proposals. No dependency edits. **OK.**

## Contract and brief compliance

| Brief item | Status |
|---|---|
| 1. settings (all §5 vars, `.env`, path defaults, rules seeding, warning when defaults are missing) | ✅ `core/settings.py`. Dotenv and env precedence are tested. |
| 2. storage (schema on startup, batch upsert, state, runs, page query, manual delete, lock via `connect()`) | ✅ functionally, but the upsert is **slow** (finding B1). |
| 3. registry (pkgutil and entry points, skip broken packages, id validation, enablement, demo, `ConnectorInfo` with `is_set` only, `push_url`, interval override, injection) | ✅ |
| 4. ingestion (`run_pull`/`ingest_push`/`emit`, source check rejects the batch, redaction, 500-char cap, debounced recompute) | ✅ |
| 5. scheduler (`max_instances=1`, `coalesce`, stream restart with backoff, 15-min and midnight recompute, startup sync and recompute, debouncer in a worker thread, clean shutdown) | ✅ I verified that APScheduler 3.11 detects `partial(run_pull, …)` as a coroutine, so scheduled pulls run on the event loop and are not left as un-awaited coroutines. |
| 6. API (all §4 routes, `ErrorResponse`, bearer with `compare_digest`, 503/401, 5 MB streamed limit, streamed import into `data_dir/tmp` that is always deleted, error mappings, query validation, manual entry through `handle_push`, 503 without `manual`) | ✅ |
| 7. SPA static serving, traversal-safe | ✅ `..`, backslash, `%2e%2e` and symlink escape are all rejected (`relative_to` after `resolve`). |
| 8. `main.py` factory with injection, NullGameService fallback, log level | ✅ (nit N3 on eager `app`). |
| 9. No CORS by default | ✅ tested. |
| Required tests | ✅ All listed categories are present. Gaps are listed under "Test quality". |

Note on the brief: item 2 says "batch `executemany`". The author followed that literally. The goal behind it is batching,
and finding B1 shows that DuckDB's `executemany` does not deliver it.

## Findings

### Blocker
None.

### Major

**B1. Upsert is row by row and holds the global lock for O(n) seconds.** See `backend/statquest/core/storage.py:148-173`.
DuckDB's `executemany` runs one `INSERT … ON CONFLICT` per row. I measured on this laptop:

| Batch | Current `finish_run` | Chunked multi-row `VALUES` into a temp table, then one `INSERT … SELECT … QUALIFY row_number() … ON CONFLICT DO UPDATE` |
|---|---|---|
| 1,000 events | 1.2 s | about 0.03 s |
| 20,000 events | 23 s | about 0.5 s |
| real `mock` backfill, 16,435 events | **20 s** | n/a |

`finish_run` runs inside `transaction(db)`, so `db.lock` is held for the whole write. During that time
`/connectors`, `/events`, every game route (the engine also takes the lock), manual entries and every other connector
block. On a fresh demo install this happens on the first page load. An Apple Health export of 1 GB or more contains
millions of records, so it would hold the lock for about an hour or more.
- Failure scenario: start a fresh demo install and open the UI. The character sheet and connectors page hang for
  about 20 s. Then upload a 1 GB `export.xml`: the app is unresponsive for a very long time.
- Fix: stage the rows in bulk, either as chunked multi-row `VALUES` (about 1,000 rows per statement) into a TEMP table or
  through an Arrow/relation insert. Deduplicate last-wins per `(source, source_event_id)`, because one batch may repeat
  an id and DuckDB refuses to update the same row twice in one statement. Then run one `INSERT … SELECT … ON CONFLICT DO
  UPDATE`. Two tests on this branch cover it: `tests/core/test_runtime.py::test_batch_upsert_is_bulk_not_row_by_row`
  (strict xfail, must pass after the fix) and the guard `test_duplicate_ids_in_one_batch_keep_the_last_event`, which
  passes now and must keep passing.

**B2. A cross-site request can write data through `/import` (CSRF).** See `backend/statquest/api/data.py:183-188`.
The endpoint has no auth by contract (it is a UI API), and a `multipart/form-data` POST needs no CORS preflight.
- Failure scenario: a malicious page runs
  `fetch("http://127.0.0.1:8000/api/v1/connectors/apple_health/import", {method: "POST", mode: "no-cors", body: formData})`
  with a crafted export. The import succeeds and fabricated data enters `raw_events`, and the page can repeat this up
  to the 2 GB upload limit. `POST /connectors/{id}/sync` and `POST /recompute` are also reachable this way, but they
  cause little harm. JSON endpoints are safe because a `text/plain` body returns 422 (verified).
- Fix: in core, reject state-changing methods (anything except GET and HEAD) on `/api/v1` with 403 when
  `Sec-Fetch-Site` is `cross-site` or `same-site`. As a fallback, return 403 when an `Origin` header is present and its
  host:port doesn't match `Host`. Exempt `/connectors/{id}/push`: it is bearer-authenticated, and phones and Shortcuts
  send no `Origin`. This is not UI auth, so it stays within the contract. It also doesn't break the Vite dev proxy,
  because the browser sees same-origin there. Two tests cover it: `tests/api/test_api.py::test_cross_site_import_is_rejected`
  (strict xfail) and `test_same_origin_import_still_works` (guard).

### Minor (suggestions, not required)

- **M1. Stream ingestion writes one `sync_runs` row per emitted batch** (`core/ingestion.py:91-96`). Each write also
  recounts every row for that source (`storage.py:181`). An MQTT connector that emits once per message, for 3 topics
  every 10 s, adds about 26k run rows per day. That makes `/connectors/mqtt/runs` useless and grows the table without
  bound. Consider one long-lived `stream` run per connection that is updated incrementally, or a time-bucketed run.
  Also keep `events_total` up to date incrementally (inserted minus pre-existing) instead of with `count(*)`.
- **M2. DNS rebinding.** There is no Host validation, so a rebinding page can read and write the whole UI API, including
  JSON routes. The B2 fix doesn't cover this. Consider an optional `TrustedHostMiddleware`, for example a
  `STATQUEST_ALLOWED_HOSTS` setting that defaults to `127.0.0.1,localhost` when `host` is loopback. This needs a
  settings and contract change, so it belongs to the orchestrator.
- **M3. Leftover upload temp files are never cleaned up.** If the process crashes or is SIGKILLed during an import, the
  `data_dir/tmp/import-*` file (up to 2 GB) stays behind. On startup, delete stale `import-*` files in
  `prepare_paths()` or `lifespan`.
- **M4. Discovery failures give no reason** (`core/registry.py:57-58, 62-63`). A connector author whose package fails
  to import only sees "Could not load connector package X". Log at least `type(exc).__name__`, plus the message
  passed through `redact`. The same applies to the debouncer log, which the orchestrator already flagged.
- **M5. `PushPayload.filename` is passed through unsanitised** (`api/upload.py:77`). The test even sends
  `../../export.xml`. Connectors shouldn't use the filename as a path, but stripping it to `PurePath(name).name` in
  core is cheap defence in depth.
- **M6. Every event is validated twice** (`core/ingestion.py:149-151`). Events are already `Event` instances, and the
  `model_dump` → `model_validate` round trip doubles CPU and peak memory for large imports. Revalidate only objects
  that aren't exact `Event` instances, for example ones built with `model_construct`. The `source` check is still
  needed.
- **M7. A rejected stream batch restarts the whole stream.** When `emit` raises `PayloadError` or `IngestionError` for one
  bad batch, the error propagates through `connector.stream`, so the connection is dropped and backoff starts
  (`core/scheduler.py:70-83`). Consider recording the failure and returning normally from `emit`, so one malformed
  MQTT message doesn't reconnect the client.

### Nits

- N1. `ConfigFieldInfo.is_set` is true for a field that only has a default (`registry.py:90`), because `values` includes
  defaults. "Set" arguably means set in the environment. Document whichever meaning is intended.
- N2. `PUT /rules` returns `ErrorResponse` on 422, not `RulesValidation`. That is consistent with the brief, but the
  frontend should know about it. Both shapes carry `errors`.
- N3. `main.py:80` builds `app = create_app()` eagerly at import time. That is cheap and does no I/O, but an invalid
  environment raises a `ValidationError` on import. The brief says "lazily/safely". A module-level `__getattr__`
  would be lazy.
- N4. `GameRuntime.last_recompute_at` is written from two threads, the debouncer and the threadpool's
  `POST /recompute`. This is harmless in CPython, but a small lock would make it explicit.

## Test quality

The tests are meaningful and would catch regressions in the critical paths: auth, limits interrupting the stream
before the tail is read, temp cleanup, traversal including the symlink escape, secret absence (including a secret
`example`), transactional rollback of events and cursor, stream restart, and debouncer spacing on a worker thread.
Nothing was skipped or weakened. These cases are missing (not required):

- push with a valid token to an unknown connector (404) or a non-PUSH connector (409)
- `Ingestion.close()` cancelling a hung pull and recording "Sync interrupted"
- a debouncer that keeps working after the recompute raises
- the B1 and B2 cases, which I added

## Commits added on `review/ws-core-claude`

- `32c056f test(core): add review xfails for bulk upsert and cross-site import`. This adds 2 guard tests (passing) and
  2 `xfail(strict=True)` tests.

VERDICT: REQUEST_CHANGES
1. Make `storage.finish_run` upsert in bulk (staged insert with last-wins dedup, then one `INSERT … SELECT … ON CONFLICT`)
   so `test_batch_upsert_is_bulk_not_row_by_row` passes (remove its xfail) and `test_duplicate_ids_in_one_batch_keep_the_last_event` stays green.
2. Reject cross-site state-changing requests on `/api/v1` (`Sec-Fetch-Site` cross-site/same-site, or `Origin` ≠ `Host`;
   push endpoint exempt) so `test_cross_site_import_is_rejected` passes (remove its xfail) and `test_same_origin_import_still_works` stays green.
