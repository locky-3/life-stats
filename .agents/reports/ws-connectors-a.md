# Connector workstream A report

## Delivered

| Connector | Behavior |
|---|---|
| Mock | Generates up to 90 days of fictional data for all 18 built-in metrics, then emits today's completed events on each pull. Seeded local-day generation preserves IDs and includes regularly spaced short nights and well-rested days. |
| Manual | Handles `ManualEntryIn` JSON, resolves canonical units and timestamps, validates the normalized event, and preserves optional notes. Each submission receives a fresh UUID4. |
| Webhook | Handles single events or batches of up to 1000 events and 5 MiB. Uses an explicit ID or the SHA-256 of canonical input JSON. Reports invalid events by zero-based index. |
| GitHub | Fetches commits, authored PR openings and merges, and submitted reviews. Uses a cursor with one day of overlap, follows REST pagination, splits over-cap searches, and reports authentication and rate-limit failures. The health check calls `/user`. |
| WakaTime | Pulls daily minutes per language with stable `date:language` IDs. The first run requests up to 90 days in weekly windows. Subsequent runs refresh today and yesterday. The health check requests a single day of summaries. |

Each connector exports `CONNECTOR` and has offline tests under `backend/tests/connectors/<id>/`.
The GitHub and WakaTime tests use fake credentials and `respx` responses. Setup, credentials,
environment variables, privacy, and troubleshooting are covered in `docs/connectors/<id>.md`.

## Running the checks

From the repository root, enter `backend` and run the backend gate.

```sh
cd backend
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

From the repository root, run `gitleaks detect --no-banner --redact`. For only this workstream's
tests, use `uv run pytest tests/connectors/{mock,manual,webhook,github,wakatime}` from `backend`.

## Decisions, gaps, and proposals

- The manual connector follows the specific UUID4 requirement. Its repeat-submission test verifies
  that identical entries produce independent rows.
- The mock and webhook connectors interpret local calendar behavior using the configured timezone.
  Manual and webhook timestamps without an offset use that timezone. For webhook retries with a
  stable measurement time, the sender can supply `ts`.
- Hosted WakaTime currently documents personal OAuth Bearer credentials for reads. The existing
  `STATQUEST_WAKATIME_API_KEY` setting accepts a `waka_tok_` token, and Wakapi keys retain Basic
  authentication. See [the authentication proposal](../proposals/ws-connectors-a-wakatime-auth.md).
- GitHub counts a merge when a PR authored by the configured user is merged. GitHub commit search
  covers default branches and visibility follows the token's permissions. GitHub and WakaTime
  were verified with offline fixtures. Authenticated live calls require account credentials.
- The checkout contains the frozen engine and API interfaces. Tests verify the demo's short-night
  and well-rested measurements directly. End-to-end rendering of buffs and debuffs requires the
  engine and app workstreams.
- Dependencies added: none. Frozen contract files were kept as supplied.

## Final verification output

All commands exited 0 on the implementation commits before this report.

```text
uv sync
Resolved 96 packages in 3ms
Checked 96 packages in 2ms

uv run ruff check .
All checks passed!

uv run ruff format --check .
22 files already formatted

uv run mypy
Success: no issues found in 14 source files

uv run pytest
collected 73 items
73 passed in 1.36s

gitleaks detect --no-banner --redact
1:56PM INF 9 commits scanned.
1:56PM INF scanned ~357762 bytes (357.76 KB) in 145ms
1:56PM INF no leaks found
```

## Fix round 1

Rebased onto `main` at `d96f978`. The frozen contract files match that revision. The four
review xfails now run as ordinary regression tests.

- **Mock.** Backfills missed local days from the last successful sync within the 90-day
  limit. Seeded short nights and great days can cluster, and fitness follows a smooth curve
  anchored to the first sync date. Today's short sleep ends at local midnight so it is
  available for the debuff as soon as the day starts. The next sync after rollover restores
  the seeded historical sleep under the same date-based ID. Yesterday always has a
  workout of at least 30 minutes. Tests cover the backfill limit, DST, the midnight
  thresholds, stable IDs on rollover, and the historical patterns.
- **Webhook and manual.** The webhook dedupe hash includes the receipt timestamp when the
  input omits `ts`. Stable explicit IDs and hashes for timestamped payloads continue to
  support idempotent retries. Unknown metric kinds get a clear indexed error. Tests also
  pin the existing handling of local timestamps at DST transitions.
- **WakaTime.** Incremental pulls start one local day before the last successful sync,
  bounded to 90 days. Newest-first requests recover recent summaries when the provider
  explicitly denies access to a date range. Tests cover missed days, the history bound,
  402 and 403 range denials, and a denial for today. Hosted account behavior was tested
  using HTTP fixtures.
- **GitHub.** Commit searches replay 30 days before the last successful cursor, within the
  90-day limit. Large searches persist unfinished windows as connector state and resume
  them on subsequent pulls. The cursor advances to the completed search's upper bound.
  Search HTTP 422 errors point to the configured username. Tests cover delayed indexing,
  quota checkpointing, incomplete and unsplittable searches, and secondary rate limits.

The demo sleep ID changed from a timestamp-based ID to a date-based ID. A local database
seeded by the earlier trial implementation may therefore contain overlapping fictional
sleep records. Each connector's documentation describes its updated sync and retry behavior.
Dependencies and proposals added this round: none.

Run the backend gate and repository gitleaks command from the earlier verification section.

```text
uv sync
Resolved 96 packages in 3ms
Checked 96 packages in 2ms

uv run ruff check .
All checks passed!

uv run ruff format --check .
25 files already formatted

uv run mypy
Success: no issues found in 14 source files

uv run pytest
collected 90 items
90 passed in 0.68s

gitleaks detect --no-banner --redact
116 commits scanned.
scanned ~2085244 bytes (2.09 MB) in 270ms
no leaks found
```
