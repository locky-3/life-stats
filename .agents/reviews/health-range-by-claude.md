# Review: health-range (round 1), by Claude

Reviewed `feat/health-range` @ 5301d32 against `20f7c99`. Author: Codex.

## Gates (run in `backend/`, worktree `review/health-range-claude`)

| Gate | Result |
|---|---|
| `uv sync` | ok |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 69 files already formatted |
| `mypy statquest` | no issues in 39 source files |
| `pytest -q` | 582 passed, 2 warnings (httpx/starlette deprecation, FastAPI telemetry) |
| `gitleaks detect --no-banner` (root) | 577 commits scanned, no leaks |

## Findings

No blocking findings. Details of what was checked, then the non-blocking findings.

### Auth and cross-origin (OK)

- `DELETE /connectors/apple_health/events` has `Depends(require_webhook_token)`. That is the push
  check, moved out of `push()` unchanged: 503 if the token is unset or empty, constant-time
  `hmac.compare_digest`, 401 with `WWW-Authenticate: Bearer`.
- `install_origin_guard` (`api/runtime.py:57`) exempts only `POST` + `WEBHOOK_PATH`. `DELETE` is
  not exempt, so the delete is guarded by both the token and the origin check (cross-site /
  same-site `Sec-Fetch-Site`, mismatched `Origin`). It is stricter than the other UI writes
  (`DELETE /events/manual/...`, `/manual-entries`, `/import`), which have only the origin guard.
  A browser attacker cannot supply the bearer token, a custom `Authorization` header forces a
  preflight, and the API sends no CORS headers. `test_delete_requires_token_and_enforces_origin_guard`
  covers 401, 403 (bad `Origin`) and 503.
- The documented Caddy proxy forwards only `POST .../push`, so the delete is not reachable
  through it. The log line records only the count; the token is never echoed.
- Design note, not a defect: the proposal said "token- or loopback-protected". Token-only means the
  endpoint is unusable (503) on a server with no `STATQUEST_WEBHOOK_TOKEN`. ADR 0015 documents
  this choice; the guide notes tell the user to set the token.

### Day anchoring: delete-day == aggregate-day (OK)

- `SOURCE_EVENTS_BY_DAY` is the same expression `source_daily_metrics` already used (now shared),
  and it matches `dbt/models/staging/stg_events.sql`:
  `CAST(timezone(tz, CASE WHEN kind IN end_kinds AND end_ts IS NOT NULL THEN end_ts ELSE ts END) AS DATE)`
  vs `coalesce(end_ts, ts)` in the delete. These are equivalent. The end-anchored list comes from
  `METRIC_KINDS` in both places, and the timezone is `settings.timezone` in both (dbt runner and
  `runtime.settings.timezone`).
- Deleting through DuckDB `timezone()` instead of Python arithmetic gives correct 23 h and 25 h
  days. The DST test covers both Warsaw transitions with microsecond-edge rows, an overnight
  session, a sleep without `end_ts`, and cross-midnight workouts, and checks that the
  `/metrics/daily?source=` aggregate and the delete select the same rows.
- Source isolation: every statement is `source = 'apple_health'`. The `all` branch selects ids
  from a CTE already restricted to `source = ?`. Rows with the same `source_event_id` in
  `manual` and `webhook` survive (tested). All user input is bound; only static SQL is
  concatenated.

### Origin classification (OK, probed)

- Export identities are `sha256` of `[record_type, ...]` / `[SLEEP_TYPE, ...]`. Shortcuts
  identities are `["shortcut-total", ...]` / `["shortcut", ...]`. A collision is impossible, so an
  export row can never be classified as Shortcuts.
- The reverse (a Shortcuts row classified as export, and so deleted by `origin=export`) needs the
  rehashed identity to differ. I probed 16 Shortcuts rows through the API (single and aggregate)
  with values `0.1+0.2`, `1e22`, `1e-7`, `5`, `0`, `3e-300`, `1.79e308`, sub-microsecond fractional
  seconds, mixed `+01:00`/`+02:00` offsets, across a DST day. `origin=export` deleted 0 and
  `origin=shortcuts` deleted 16 of 16.
- `git log -S` on the connector shows the identity formats never changed since the connector was
  introduced (718b537 `"shortcut"`, 365e6dd added `"shortcut-total"`), so existing rows classify
  without a migration. Nothing else writes `source='apple_health'`.
- Signed zero is handled (`-0.0` hashes differently from `0.0`).
- Consequence worth knowing: `origin=export` means "not provably Shortcuts". A hypothetical future
  Apple Health writer with a third identity format would be treated as export.

### Input validation (OK)

- `start`/`end` must match `^[0-9]{4}-[0-9]{2}-[0-9]{2}$` and parse with `date.fromisoformat`
  (`2026-02-29` and `0000-01-01` give 422). Reversed range and more than 3660 inclusive days give
  422; the boundary is `0 <= days < 3660`, so 3660 inclusive days pass and 3661 fail (both tested).
- `kinds`: split on `,`, stripped, each must be in `METRIC_KINDS`; `kinds=` and `a,,b` give 422.
  `origin` is a `Literal`, so anything else gives 422.
- `since`/`until` must carry an offset; naive, date-only and epoch values give 422;
  `since >= until` gives 422; `OverflowError` from `astimezone` is caught; bounds on a
  non-Apple-Health connector give 422. Bounds are validated before the upload is read.
- `origin=export|shortcuts` pulls the matching rows into Python (at most 3660 days of rows) and
  binds the id list back. This is fine for the intended use; it is the only part that scales with
  history size.

### Recompute, state, idempotency (OK)

- The delete runs in one transaction and also refreshes `connector_state.events_total` by
  recount. It does not touch `state`, `last_sync_at`, `last_status` or `sync_runs`, so no sync
  cursor is disturbed (the connector is push-only anyway). It calls
  `runtime.ingestion.request_recompute()` (the debounced path used by manual deletes) only when
  `deleted > 0`. A repeat returns `{"deleted": 0}` and skips the recompute.
- The overlap-recovery test uses the real engine (`/recompute` runs dbt) and asserts the
  dashboard totals 500 (double counted), then `events_total == 1` after the export delete, then 300.

### since/until vs the Shortcuts cutover (OK)

Checked against `docs/macos/apple-health-shortcuts.md`:

| Kind | Shortcuts takes (strict *is after* `Cutover`) | Export takes (`since < anchor <= until`) |
|---|---|---|
| Steps | **start** > Cutover (window start clamped to Cutover) | **start** <= until |
| Sleep | **end** > Cutover | segment **end** <= until, before session merging |
| Workout | **end** > Cutover | **end** <= until |

Each kind uses the same anchor on both sides, and the comparison operators are exact
complements, so there is no gap and no overlap at the cutover instant. Filtering before hourly
bucketing and session merging is the right order. The partial cutover-hour step bucket keeps its
hour identity and is upserted. The sleep session cut at the cutover gets a new identity, and the
guide notes (delete the wake-up day of the full session first) cover it.

Is the end-to-end test real? Mostly. It drives the real import, push, delete and recompute
path; the Shortcuts window starts exactly at the cutover (as in the recipes' clamp), so the result
of 300 = export 100 (08:15) + Shortcuts 200 (the 08:25 sample) is a true seam check. It covers
steps only. Sleep seam and workout seam are covered only by the import-filter test, not by an
end-to-end recompute.

## Non-blocking findings

1. **Low (docs, must follow)** - `docs/macos/apple-health-shortcuts.md:223-237` still says
   "The API cannot remove Apple Health events today ... until the server offers a range delete",
   and `docs/connectors/apple_health.md` does not mention `since`/`until` or the delete. The
   branch changes no docs; the report supplies the "Guide notes" as a hand-off. These notes must
   land before the feature is announced, or the guide contradicts the API.
2. **Low** - the recovery recipe in the report deletes `kinds=steps,sleep,workout` but the bounded
   re-import (`until`) applies to **all** kinds. For `distance` and `active_energy` (hourly
   buckets, same identity formula) the cutover-hour bucket is overwritten with a truncated total,
   and Shortcuts recipes do not supply those kinds afterwards, so about an hour of distance and
   energy is lost. CONTRACTS.md notes that a partial hourly total replaces an existing one; the
   guide should say it, or tell the user to include those kinds in the delete and accept it.
3. **Nit** - `core/storage.py:16` imports `is_shortcut_event` from a connector module. `api/data.py`
   already imports from `connectors.github.profile`, so there is precedent, but identity logic
   living in the connector and imported by core storage is a mild coupling.
4. **Nit** - `since == until` is a 422 although it denotes an empty (not invalid) window. Harmless.
5. **Nit** - with a bad query and a missing token, which error wins depends on FastAPI's
   dependency order; no information leak either way (both 4xx, no data).

No strict-xfail repro tests were needed; I found no failing scenario.

VERDICT: APPROVE
