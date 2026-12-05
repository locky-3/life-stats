# ws-engine review by Codex

## Round 1

At `6466ba8`, the review requested fixes to rules-save sequencing, nested dbt execution, YAML validation, requested-day reads, and numeric boundaries. Decisions 0004–0006 specified evaluator semantics, incomplete-day handling, and buff kinds in history.

## Round 2

At `c1d9e2c`, fixes for save sequencing, dbt isolation, YAML validation, and the default morning demo were verified. Five issues remained: empty current-day windows, fallback generation consistency, midnight and far-future reads, integer version validation, and numeric boundaries. Decision 0011 and its amendment set the supported range, comparison tolerance, and XP floor.

## Round 3

Reviewed `feat/ws-engine` at `0b92862`. Its merge base with current `main` (`5b90a87`) is `1392440`. I separately applied the feature diff to a temporary copy of `main` to test with core, both connector sets, and the mock follow-up. The feature diff applied cleanly. The 26 changed files fall within the owned paths and agent records, and `git diff --check main...feat/ws-engine` passed. The feature diff leaves the frozen API and engine contracts intact.

### Checks

| Check | Result |
| --- | --- |
| `cd backend && uv sync --locked` | CPython 3.12.16 and 96 locked packages. DuckDB 2.0.1, dbt-core 1.12.8, and dbt-duckdb 1.11.1 worked together. |
| `uv run ruff check .` and `uv run ruff format --check .` | Passed on both trees. 65 files already formatted. |
| `uv run mypy` | Passed on both trees. 38 source files. |
| `uv run pytest` | Feature head: 499 passed in 41.23 s. Current `main` plus the engine diff: 508 passed in 40.27 s. Each run reported two dependency deprecation warnings. |
| `uv run pytest -q -s tests/engine/test_performance.py` | One year, 100,375 events. Recompute took 1.84 s cold and 0.65 s warm, under the 10 s budget. Stored read 0.02 s, first read after midnight 0.09 s, cached read 0.02 s, 9999-12-31 read 0.07 s, and 30-day extension 0.09 s. |
| `gitleaks detect --no-banner --redact` | 428 commits scanned. Zero leaks found. |

### Required fixes verified

1. **Small stat windows.** `backend/statquest/engine/evaluator.py:698`. With no current-day inputs, the one-day window retains yesterday's base score of 100. The three-day regression keeps all three preceding calendar slots and rolls the window forward once data arrives. Incomplete-day handling only applies on the local current day.
2. **Generation consistency.** `backend/statquest/engine/service.py:245`, `:350`, `:366`. Metrics, rules, game rows, and the generation ID commit together. The paused-reader regression runs with both a successful write and a forced game-table rollback after dbt commits. In both cases the reader returns its original snapshot and leaves the cache empty after invalidation. Subsequent reads on the existing and fresh service instances use the latest successful generation.
3. **Midnight and late unlocks.** `backend/statquest/engine/service.py:390`, `:506`, `backend/statquest/engine/evaluator.py:516`. In a real FastAPI run, `/character`, `/history`, and `/stats/STR/breakdown` for the old date all changed from 100 to 50 at midnight. The database still recorded the prior date as the computed day. The service tests also compare history and single-day reads to the next persisted rebuild. The jump only starts after all stat windows and condition offsets have expired. It advances counters to the next possible unlock, then evaluates that day in full, including any level-achievement cascade. In 32 seeded cases with varying window lengths, offsets through 366 days, and mixed criteria, every returned day and all achievement results matched full daily evaluation. The 450-day streak award and the year-9999 timing passed.
4. **Strict version.** `backend/statquest/engine/rules.py:278`. Integer `1` passes. `1.0`, `1.00`, `1.0e+0`, booleans, and numeric strings fail validation at the version field.
5. **Decision 0011.** `backend/statquest/engine/evaluator.py:228`, `:284`, `:303`, `:345`. The absolute `1e-9` quotient epsilon awards eight units for `0.7 + 0.1` per `0.1` and 99,999,999 for `99,999,999.99995` per `1`. Tests exercise both sides of the epsilon boundary, zero XP for negative values, `per >= 1e-6`, daily caps, the `10^12` per-rule ceiling, and the `10^15` level-cost ceiling. Character and stat levels at 1000 show `0/0`, and `!=` negates tolerant `==`. The rules cookbook records the limits.

### Tests and integration

The two changed level assertions now expect `0/0` at level 1000 both when entering the cap and when carrying surplus XP. The decimal-sum assertion temporarily changed in round 2 and round 2b restored its original expectation of eight. The earlier threshold fixture now uses a shortfall beyond `1e-9`, and new cases exercise shortfalls on both sides. The altered expectations follow decision 0011 as amended. No engine test was deleted or skipped in the fix round.

The real app, with fresh storage and the clock frozen at 08:15 Europe/Warsaw on 2026-12-05, registered all nine connectors. The automatic startup sync and recompute produced both `sleep_deprived` and `momentum` in 10.44 s. A separate install-day run ingested 16,460 startup events and computed 90 days. Both buffs persisted through a same-morning mock refresh and rebuild. The reasons reported 5h 39m of sleep and yesterday's 51-minute workout. History reported the correct buff kinds, and all five stat values agreed across history, character, and breakdown.

The brief's required coverage remains in the suite, including dbt day anchoring and DST, rules validation and atomic saves, rollback, persistence and service schemas, individual evaluator mechanics, and the default-suite benchmark. The YAML loader uses the SafeLoader constructors with limits on size, depth, and alias expansion. The dbt profile is local, telemetry is disabled, and engine reads parameterize user-supplied values.

### Minor suggestions

- `backend/statquest/engine/service.py:350`, `:390`. Before the first successful rebuild, a custom achievement that unlocks at level 1 can contribute XP to `/character` while `/achievements` still lists it as locked. An external rules edit in this startup state can also reuse the earlier evaluation under the empty generation key. A zero-state guard until a generation exists would keep these reads consistent.
- `backend/dbt/models/marts/daily_metrics.sql:7`. As in rounds 1 and 2, a custom metric logged as 1 km and 500 m on the same day sums to 501 under one of the source units. The catalogue needs a stated policy for mixed units on custom metrics.

VERDICT: APPROVE
