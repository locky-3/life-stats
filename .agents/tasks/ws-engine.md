# Brief: ws-engine (dbt + rules engine)

Read `.agents/tasks/_RULES.md` first. Branch: `feat/ws-engine`.

## Goal
Turn `raw_events` into game state: dbt-duckdb models for daily metrics, then a strictly validated YAML
rules engine that computes XP, levels, stats, buffs/debuffs, daily quests, streaks, achievements and titles,
exposed through the `GameService` protocol (`contracts.py`) via `statquest.engine.service.create_game_service`
(keep that exact signature). Follow CONTRACTS.md §3.3, §6 and §7 precisely.

## Owned paths
`backend/statquest/engine/**`, `backend/dbt/**`, `config/rules.yaml`, `backend/tests/engine/**`.

## Deliverables
1. **Verify compatibility first:** duckdb 2.0.1 + dbt-duckdb 1.11 + dbt-core 1.12 (as locked). If incompatible,
   add a constraint (allowed: add-only, e.g. pin within the range) and document it in your report.
2. `backend/dbt/`: dbt project with source `raw_events`, `stg_events` (adds local `day` using a `tz` var and
   day anchoring from `METRIC_KINDS`; pass end-anchored kinds as a var or generate them, but don't hard-code
   a divergent list) and `daily_metrics(day, kind, unit, sum, avg, min, max, count)`. Add dbt tests (not_null, unique
   combination). The profile is generated at runtime in a temp dir and points at `db.path`.
3. `engine/dbt_runner.py`: run dbt **in-process** (`dbt.cli.main.dbtRunner`) while holding `db.lock` and with no
   other DuckDB connection open from this process. Surface failures as `RecomputeResult(ok=False, error=…)`.
   Measure the time: `recompute()` must take < 10 s for 1 year of data (write a test, which may be marked `slow` but must run
   in the default suite unless it takes > 60 s).
4. `engine/rules.py`: pydantic models with `extra="forbid"` for the full §7 schema; cross-reference validation
   (stat ids in effects/xp/quests exist, streak ids in achievements exist, metric kinds valid via `is_valid_kind`,
   unique ids, weights > 0, …). Error messages are path-prefixed and human-readable. Load only with `yaml.safe_load`.
   Reject YAML anchors/aliases bombs (cap the size: text ≤ 200 KB, nesting depth).
5. `engine/evaluator.py`: pure functions over daily metrics (easy to unit test). Follow the evaluation order in §7.
   Window means, buff multipliers, clamp 0..100, the levelling formula, per-stat XP and levels, quest completion XP,
   streak current/best/active_today, achievement unlock day + progress + one-time XP, titles (first match;
   `top_stat` = the highest stat value that day), `delta_7d`, `reason` templating (`{value_hm}` = "5h 10m").
   "Today" is incomplete: include it. Inject a clock (`today` provider) for tests.
6. `engine/explain.py`: `StatBreakdown.explanation` as plain-language bullets that answer "why is my VIT low?", e.g.
   "Sleep 5h 10m vs target 8h → 65% of this input", "Debuff Sleep Deprived: ×0.8", "7-day average pulled down by
   2 days without data".
7. `engine/service.py`: `GameService` implementation persisting results to `game_*` tables (full recompute,
   atomic swap so readers never see a half state) and serving every protocol method from those tables. Rules file
   save is atomic (write to a temp file, then `os.replace`). Thread-safe w.r.t. `db.lock`.
8. `config/rules.yaml`: polished, well-commented defaults. Five stats (STR, VIT, INT, FOCUS, ENV) as in §7, ~8 XP
   rules, ≥ 6 buffs/debuffs including `sleep_deprived` (slept < 6h → INT ×0.8), `well_rested`, `stuffy_air` (CO2 avg
   > 1000 → FOCUS/INT debuff), `in_the_zone` (deep work), `couch_potato`; ~8 daily quests, ~4 streaks, ~12 achievements,
   a fun title ladder. Comments must teach users how to edit the file.

## Tests (required)
Rules validation (valid default file; many invalid cases with expected error paths); evaluator unit tests for each
mechanic with hand-computed expectations; dbt integration (seed `raw_events` via the `db` fixture → recompute →
assert `daily_metrics`, including sleep anchored to the wake day across midnight and timezone handling); service
methods return valid `schemas` models; save_rules atomicity and the invalid path; performance with 1 year of
synthetic events.

## Definition of done
All deliverables, `_RULES.md` checks green, report written (including a short "rules cookbook" section that
ws-devops-docs can lift into the docs).
