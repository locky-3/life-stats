# ws-engine review by Codex

## Round 1

At `6466ba8`, the Codex review requested fixes to rules-save sequencing, nested dbt execution, YAML validation, requested-day reads, and numeric boundaries. The orchestrator also requested incomplete-day handling and a positive morning buff. Decisions 0004–0006 specify evaluation semantics, incomplete-day handling, and buff kinds in history.

## Round 2

Reviewed `feat/ws-engine` at `c1d9e2c`, based on `main` at `a3560a4`. Decision 0010 is present. The merged core and connectors-a work with the real engine in demo mode. Independent probes reproduced contract violations in the incomplete-day window, requested-day reads, strict version validation, and XP mechanics.

### Checks run

| Check | Result |
|---|---|
| `cd backend && uv sync --locked` | Python 3.12.16, 96 packages. DuckDB 2.0.1, dbt-core 1.12.8, and dbt-duckdb 1.11.1 built and tested the models together. |
| `uv run ruff check .` and `uv run ruff format --check .` | Passed. 52 files already formatted. |
| `uv run mypy` | Passed on 31 source files. |
| `uv run pytest` | 390 passed in 30.96 s, including the default-suite performance test. Two dependency deprecation warnings. |
| `uv run pytest -q -s tests/engine/test_performance.py` | 100,375 events over a year. Cold 1.90 s, warm 0.69 s. Both under 10 s. |
| `gitleaks detect --no-banner --redact` | 206 commits scanned. Zero leaks found. |
| `git diff --stat main...feat/ws-engine` and `git diff --check main...feat/ws-engine` | 26 files, all inside workstream paths or agent records. Clean whitespace check. No dependency or frozen contract changes in the feature diff. |

### Round-one verification

- **Save and recompute.** The same database lock covers atomic replacement and the rebuild, which consumes the saved text. The concurrency test confirms that two saves apply their respective rules in order. With dbt forced to fail, a real `PUT /api/v1/rules` returned HTTP 500, the new YAML was readable, and the previous character name stayed active. The service raises `RulesApplyError`, separate from `RulesValidationError`.
- **dbt isolation.** The service refuses a same-thread nested call before invoking dbt. A different thread waits for the connection to close. Both the actual database implementation and the locked CPython 3.12 runtime use `RLock._is_owned()`. The representation fallback correctly extracts the owner from the CPython representation tested by the suite. See the portability note below.
- **Validation.** Malformed constructors, an impossible unquoted date, a lone surrogate, repeated merge keys, unsafe tags, and alias depth and size limits are covered. Numeric strings and booleans in numeric fields are rejected. The schema version still accepts a float, as detailed below.
- **Requested-day reads.** A day after the stored range has the correct streak state and matching buff and stat modifiers in the ordinary case. A pre-tracking day chooses the first eligible title or “Novice”. The snapshot and fallback problems below remain.
- **Precision.** The 999-XP boundary at base 1 and growth 1 now enters level 1000 with zero XP into the level. Strict `<` and `>`, relative tolerance for `==`, `<=`, and `>=`, and the 79.998 stat achievement case are covered. The separate `!=`, floor, and cap cases below still disagree with the contract.
- **Morning demo.** A FastAPI `TestClient` used the real app, a fresh data directory, demo mode, and a frozen Warsaw clock at 08:15 on 2026-12-05. The mock startup pull ingested 16,460 events and recompute covered 90 days. The current sheet had `sleep_deprived` after 5h 39m of sleep and `momentum` after yesterday’s 51-minute workout, plus `stuffy_air`. History reported the correct kind for every active buff ID. All five stat values matched the breakdown and history, agreed with their listed multipliers within display rounding, and stayed within 0–100. With no FOCUS inputs yet, its base was 62.68, matching the prior scores inside the morning window. Growth 1.2 produced level 24 at 37,146 XP, with progress below the next-level cost.
- **Coverage and ownership.** I compared the engine tests with round one. The changed assertions account for full-precision values, the changed level boundary, and requested-day evaluation, with no deleted or skipped tests. The new assertion for the XP minimum tests the new restriction described below. Decision 0010 keeps the API’s engine-unavailable assertions and injects `NullGameService` explicitly. The existing suite exercises local day anchoring and DST, dbt handle release, the game-table transaction, every service method and schema, atomic rules saves, and the individual rule mechanics. The cookbook covers the requested editing examples. dbt telemetry is disabled and the tested demo path runs locally.

## Major findings

1. **A stat can reset to zero first thing in the morning.** `backend/statquest/engine/evaluator.py:562`, `:566`. Use a valid one-day Strength window with steps and workout inputs. Give both inputs their target values yesterday and give neither input data today. The evaluator returned a base of 100 yesterday and 0 today. The empty current day still takes up a slot in the calendar window, so the one-day window contains no previous scores. Decision 0005 says to leave today out of the window in this case and keep the window over previous days. The current regression test uses a window large enough to retain all of its fixture’s prior data.
2. **A failed rebuild can mix generations and leave the fallback cache stale.** `backend/statquest/engine/service.py:182`, `:188`, `:340`, `:355`. I paused a request for tomorrow’s buffs after it copied the old metrics. I then inserted a 35-minute workout, let the real dbt build commit the new metrics, and forced the game-table write to fail. The failed rebuild kept the old game metadata and cleared the cache. Resuming the paused reader put its old view back under the still-current cache key. The existing service then returned no buff for tomorrow, while a fresh service reading the same DB returned the offset-one workout buff. A fallback needs metrics from the same successful generation as its rules and rows, and work started before invalidation must be unable to repopulate the current cache.
3. **Requested dates can disagree across endpoints or omit earned XP.** `backend/statquest/engine/service.py:456`, `:646`, `:674`. Through TestClient, I computed today’s one-day Strength with steps present and workout still missing. After advancing the local clock, `/character?day=<yesterday>` correctly reapplied past-day scoring and returned 50, while `/history` for the same date still returned 100. Separately, a valid streak with `missing: true` and a 450-day achievement worth 1,000 XP gave 0 total XP in the day-500 view. Full evaluation through the same date unlocked the achievement and gave 1,000 XP. The 400-day shortcut extrapolates the streak count and assumes XP has stopped changing, even when streak and days criteria can unlock later.
4. **Strict validation still accepts a floating-point schema version.** `backend/statquest/engine/rules.py:278`. Changing an otherwise valid document to `version: 1.0` or `version: 1.00` returned an empty error list. The literal compares equal to integer 1, and the validator only guards against booleans. Require an integer version before matching its value.
5. **Thresholds and level progression still alter valid results.** `backend/statquest/engine/evaluator.py:202`, `:227`, `:250`, `:288`, `:300`, and `backend/statquest/engine/rules.py:184`.
   - With `value=99,999,999.99995`, `per=1`, and `xp=1`, the evaluator awarded 100,000,000 XP. Exact floor gives 99,999,999. The tolerance rounded a real shortfall upward. The `!=` condition also borrows the equality tolerance. For 100 and 100.00000001 it returns false, although §7.1 limits tolerance to `==`, `<=`, and `>=`.
   - A positive `per: 1.0e-308` with `daily_cap: 10` now fails validation. It was accepted before this fix round, and the revised helper already returns 10 for ten raw units without an exception. Conversely, an uncapped rule with `per: 1.0e-6`, `xp: 1000`, and two raw units returns 1 billion XP instead of 2 billion, which fits the existing BIGINT columns. §7.1 applies a cap when the rule specifies one.
   - With base and growth both 1, 1,000 total XP returns `(level=1000, xp_into_level=1, xp_for_next_level=1)`. The formula gives level 1001 and zero progress into it. Limits on title and achievement criteria do not constrain the derived level. The cost ceiling also changes representable results. At level 52 with base 1 and growth 2, the helper returns 1,000,000,000,000,000 instead of 2,251,799,813,685,248. Preserve formula results within the supported storage range and handle genuinely unrepresentable results explicitly.

## Minor findings

- `backend/statquest/engine/service.py:109`. The representation fallback cannot prove that the current thread is outside the lock if the representation omits an owner. In that case it returns false and allows recompute. The supported runtime uses the native owner check. A future database lock implementation would need a reliable ownership check to preserve the dbt invariant.
- `backend/dbt/models/marts/daily_metrics.sql:7`. The round-one custom-unit ambiguity remains. Mixing 1 km and 500 m under one custom kind produces 501 with one of the source units. The catalogue allows arbitrary units for custom kinds, so the normalization policy still needs a contract decision.

VERDICT: REQUEST_CHANGES
1. Keep the prior stat window when none of the current day’s inputs has data.
2. Use a single successful generation for fallback metrics, rules, and rows, and prevent stale cache publication across rebuilds.
3. Keep history and single-day reads consistent after midnight and preserve XP and level changes beyond the fallback horizon.
4. Require the exact integer schema version.
5. Apply the specified floor, comparison, XP cap, and leveling semantics across the supported numeric range, with regression cases for the boundaries above.
