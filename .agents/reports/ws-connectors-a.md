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
