# Review: ws-core by claude (Claude Opus 5.5), round 2

Reviewed head: `feat/ws-core` @ `edd8bb4` (fix commit `c9c8695`, rebased onto `main` @ `9d0161a`).
Review branch: `review/ws-core-claude`, recreated from `feat/ws-core`.

## Round 1 (head `231ac23`), in short

I requested changes for two majors, and both had strict-xfail tests:
- **B1**: `finish_run` upserted row by row with `executemany`, about 1k rows/s, while it held `db.lock`.
- **B2**: a cross-site `multipart/form-data` POST to `/connectors/{id}/import` could write data (CSRF).

The orchestrator also required **decision 0003**: `next_cursor` and `cursor` with lossless tie paging, and demo
auto mode as defined in §4. The fix round also had to guarantee that recompute is never called from a thread that holds
an open DuckDB connection. I suggested minors M1–M7 and nits N1–N4.

## Summary

All four required fixes are present and correct. I checked each one by reading the code, by running the tests, and with
my own probes. The optional items (cleanup of stale import files, filename sanitising, stream resilience, and
debouncer logging) work and caused no regressions. The tests were strengthened, not weakened. I found no new defects
that require changes. A few minor points follow, as suggestions only.

## Check results (run by me on `edd8bb4`)

```text
uv sync --locked                      ok (96 packages)
uv run ruff check .                   All checks passed!
uv run ruff format --check .          26 files already formatted
uv run mypy                           Success: no issues found in 21 source files
uv run pytest                         86 passed, 2 warnings (FastAPI/Starlette deprecations), 0 xfail/skip
gitleaks detect --no-banner --redact  no leaks found
git diff --check main...HEAD          exit 0
```

The E501 in `schemas.py` that the author's report mentions is gone. `main` fixed it in `9d0161a`, and the branch is
now based on that commit.

I also ran a runtime smoke test with `uv run statquest` on port 8765, an empty data dir, and a planted
`data/tmp/import-stale` file:
- `/health` returned 200, and the stale import file had been deleted at startup.
- An import with `Origin: https://evil.example` returned 403.
- `POST /recompute` with `Sec-Fetch-Site: cross-site` returned 403.
- A same-origin `POST /manual-entries` (`Origin: http://127.0.0.1:8765` and `Sec-Fetch-Site: same-origin`) passed the
  guard, and so did the same request with no such headers. Both then returned 503, which the contract specifies when
  `manual` is not installed. This branch has no connector packages.
- `GET /events?cursor=zzz` returned 400 `ErrorResponse`.
- The server shut down cleanly on SIGINT.

## Ownership

`git diff --stat main...feat/ws-core` shows only `backend/statquest/{core,api}/**` (not `schemas.py`), `main.py`,
`backend/tests/{core,api}/**`, the ws-core report, the ws-core proposals and this review. There are no dependency or
contract edits. **OK.**

## Verification of the round-1 required fixes

### 1. Bulk upsert ✅
`storage.upsert_events` (`core/storage.py:128-170`) works in three steps:
1. It stages rows in 1,000-row chunks, using `unnest` of typed list parameters, into a TEMP table that carries a
   `batch_position`.
2. It runs one `INSERT … SELECT … QUALIFY row_number() OVER (… ORDER BY batch_position DESC) = 1 ON CONFLICT DO UPDATE`.
3. It drops the staging table. All of this runs inside the existing `transaction(db)`.

Rollback is safe: the TEMP table is transactional, and the connection is closed after every use anyway.
- `test_batch_upsert_is_bulk_not_row_by_row` now runs with no xfail and passes.
- The guard `test_duplicate_ids_in_one_batch_keep_the_last_event` was strengthened. The two versions of the event now
  sit on opposite sides of a chunk boundary, and last-wins still holds.
- My benchmark, insert then update of the same batch:

  | Batch | Insert | Update |
  |---|---|---|
  | 20k events | 0.10 s | 0.08 s |
  | 200k events | 0.88 s | 0.73 s |

  The 20k insert took 23 s in round 1.
- A correctness probe confirmed that list binding is exact for these cases:
  - non-UTC offsets: +02:00, −09:30, and a DST `fold=1` time in Europe/Warsaw
  - microseconds
  - `end_ts` that is NULL or set
  - non-ASCII and U+2028 attribute values, and `null` attribute values

  Each value read back equals the UTC-normalised input.

### 2. Cross-site write rejection ✅
`install_origin_guard` (`api/runtime.py:57-81`) covers POST, PUT and DELETE under `/api/v1`, and it handles
`root_path`. It rejects a request with 403 `ErrorResponse` in either of these cases:
- `Sec-Fetch-Site` is `cross-site` or `same-site`.
- `Origin` is present, and there is more than one `Origin`, or there is no `Host`, or the `Origin` is not
  `http(s)://<host>`.

`Origin: null` is rejected. Requests with neither header pass, which matches the contract's support for header-less
clients. Only `POST …/connectors/<id>/push` is exempt, and its bearer check still applies (tested).
- I checked path tricks. Starlette matches on the decoded `scope["path"]`, so `webhook%2Fimport/push` can't match the
  exempt regex and can't route to import. `//api/v1/…` and trailing-slash variants either hit the guard or don't route.
- The Vite dev proxy on `feat/ws-frontend` uses `changeOrigin: false`, so `Host` stays `localhost:5173` and matches
  `Origin`. Dev mode is unaffected.
- `test_cross_site_import_is_rejected` was un-xfailed and parametrised over 5 header variants. It also asserts that
  nothing was written. `test_same_origin_import_still_works` stays green. Further tests cover PUT and DELETE, and push
  with a bearer token.

### 3. Decision 0003 ✅
- **Cursor**: `events_page` orders by `ts DESC, source DESC, source_event_id DESC`, as §4 requires, and filters with a
  row comparison `(ts, source, source_event_id) < (…)`. `next_cursor` is URL-safe base64 of the JSON
  `[iso_ts, source, id]` of the last item, and it is set only when there is another page.
- **`before`**: still an exclusive filter, and `next_before` is still returned.
- **Cursor decoding** has a length cap and strict base64. It requires a timezone-aware timestamp, a source that matches
  the connector-id pattern, an id of 1 to 256 characters, and no lone surrogates. Every failure maps to 400.
- **Tests**: tie paging across sources is tested with a `microsecond=123456` timestamp and the ids `é` and `alpha`, and
  malformed cursors are parametrised. My own probe paged 7 rows with the same timestamp in pages of 2, with no gaps,
  no duplicates and a stable order.
- **Demo auto mode** (`core/registry.py:145-159`) now matches the §4 wording. A real source is either a configured
  PULL/STREAM connector, or a PUSH connector that has resolved settings, is on the allowlist, or is `webhook` with a
  token. `manual` and `mock` are excluded. The matrix is tested.

### 4. Recompute never runs on a thread that holds a DuckDB connection ✅
I traced every caller:
- **Debouncer** (startup, 15-min, midnight, and post-ingest/delete): `asyncio.to_thread(recompute_scheduled)` on a
  fresh pool thread. `request_recompute` is only ever called on the event loop, after `finish_run` has returned and its
  connection is closed.
- **`POST /recompute` and `PUT /rules`**: both are sync routes running in the AnyIO threadpool, with no connection
  open.

`SimpleDatabase.connect()` holds `lock` for the connection's lifetime, so no other thread can have a connection open
while the engine holds `lock`. `test_recompute_entry_points_allow_an_independent_duckdb_connection` covers the startup,
manual and debounced paths with a service that opens its own connection under a different configuration, the way dbt
does.

## Optional items (checked for regressions)
- **Stale import cleanup** (`core/settings.py:98-105`) runs only from `lifespan`. It skips a symlinked `tmp`, removes
  only `import-*` regular files, and `unlink` removes a symlink itself, never its target. It logs only the exception
  type. Verified live. ✅
- **Filename sanitising** (`api/upload.py:78-87`) takes the basename for both separators and rejects empty names, `.`,
  `..` and NUL. Names longer than 255 characters are truncated with the extension kept. ✅
- **Stream resilience** (`core/scheduler.py:70-77`): a `PayloadError` from one batch is recorded and swallowed, so the
  stream stays connected (tested). Storage failures (`IngestionError`) still reconnect with backoff. ✅
- **Debouncer logging** includes `type(exc).__name__` and no message, which avoids secret leaks. A test confirms the
  debouncer recovers after a failure. ✅

## Findings

### Blocker
None.

### Major
None.

### Minor (suggestions, not required)
- **R2-1. Reverse proxies that rewrite `Host` break UI writes.** `api/runtime.py:69-79` compares `Origin` with `Host`
  even when `Sec-Fetch-Site: same-origin` is present. Behind nginx's default `proxy_set_header Host $proxy_host`, every
  UI POST, PUT and DELETE returns 403, while push keeps working.
  - Failure scenario: a user puts StatQuest behind a default nginx config at `https://stats.lan`. Manual entries and
    rule saves fail with "Cross-site API requests are forbidden".
  - Fix options: trust `Sec-Fetch-Site` when it is present and fall back to `Origin` only when it is absent. Or keep the
    current check and have ws-devops-docs say that a proxy must preserve `Host`. This isn't a contract violation,
    because the deployment target is local or compose on `127.0.0.1`.
- **R2-2. Defaults count as "resolved settings" in demo detection.** `Registration.settings.values` includes
  `field.default` (`registry.py:118-122`). A PUSH connector that only has an optional field with a default would
  therefore count as a real source and turn demo off on a fresh install. No PUSH connector today (`webhook`,
  `apple_health`) has a defaulted field, so this is latent. This is the same root cause as round-1 N1.
- **R2-3.** An invalid `cursor` returns 400, while other invalid query values return 422. That is acceptable, because
  the contract leaves it open, but the frontend should treat both as "restart from page 1".
- These round-1 minors are still open and remain suggestions: M1 (one `sync_runs` row per stream batch), M2 (DNS
  rebinding and Host allowlist, which is the orchestrator's call), M6 (every event validated twice), and nits N1, N3
  and N4.

## Test quality
The new tests are meaningful, and they would fail if any of the four fixes were reverted. Both review xfails are gone
and now pass as plain tests. The only removed assertion is `filename.endswith("export.xml")`, which became the stronger
`== "export.xml"`. Nothing was skipped or weakened.

## Commits added on `review/ws-core-claude`
- This review document only. No test commits were needed this round.

VERDICT: APPROVE
