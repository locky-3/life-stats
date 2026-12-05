# ws-connectors-a follow-up

## Changes

- The mock connector guarantees a night under six hours ending today and a workout of at least
  30 minutes yesterday on the first successful pull (`since is None`). The short night ends four
  elapsed hours after local midnight or at the pull time, whichever comes first.
- Later pulls generate the seeded pattern. Once the seeded sleep session ends, it replaces the
  first-pull sleep under the same ID. Workouts use the same start time and ID whether they are
  guaranteed or seeded. If the seed called for a rest day yesterday, the first pull leaves one
  workout in the upserted history.
- The GitHub docs explain the API cost of replaying the 30-day commit-search window each hour.
  The Wakapi setup links to the Wakapi README. Both doc edits were checked offline.

## Verification

Run the mock regression tests from `backend/` with `uv run --offline pytest tests/connectors/mock`.
The tests cover first-pull guarantees at midnight, before dawn, and after the daylight-saving
transition, plus stable event IDs and replay behavior. In 720 hourly pulls over 30 days, upserting
by source and event ID produced workouts on 12 of 30 days. A fresh 90-day pull produced workouts
on the same 12 days in that window. All 30 completed sleep records matched the fresh backfill.

| Check | Result |
| --- | --- |
| `uv sync --offline --locked` | CPython 3.12.16, 96 packages installed |
| `uv run --offline ruff check .` | All checks passed! |
| `uv run --offline ruff format --check .` | 52 files already formatted |
| `uv run --offline mypy` | Success: no issues found in 33 source files |
| `uv run --offline pytest` | 224 passed, 2 warnings in 13.57s |
| `gitleaks detect --no-banner --redact` | no leaks found |
| `git diff --check` | Clean |

The two pytest warnings came from FastAPI's OpenTelemetry import and Starlette's HTTPX test client.

## Scope and known gaps

No contract deviations, dependencies, or proposals. Older demos retain any workout rows already
inserted on seeded rest days. This change stops adding them after the first sync of a fresh demo.

## Fix round 1

- Rebased onto `main` at `193d263` and verified that the contract files match it.
- The first pull stores the short night's wake time in connector state. Same-day pulls use the
  stored time and seeded duration to reproduce the same event. When a later day starts, pulls
  use seeded sleep and drop the stored wake time. The workout guarantee still applies only on
  the first pull.
- Removed the regression test's `xfail` marker and verified the failure before fixing it. The
  test now checks exact event equality and re-emission, including a pre-dawn install on the
  Warsaw DST transition date. The 30-day simulation runs 721 elapsed hourly pulls across the
  repeated hour and verifies seeded sleep, bounded workout history, and no future events.
- Updated the demo docs to describe the two first-sync guarantees and their replay behavior.

| Check | Result |
| --- | --- |
| `uv sync --offline --locked --python 3.12` | CPython 3.12.16 |
| `uv run --offline --locked ruff check .` | All checks passed |
| `uv run --offline --locked ruff format --check .` | 52 files already formatted |
| `uv run --offline --locked mypy` | No issues in 33 source files |
| `uv run --offline --locked pytest` | 229 passed, 2 existing deprecation warnings |
| `gitleaks detect --no-banner --redact` | No leaks found |
| `git diff --check` | Clean |
