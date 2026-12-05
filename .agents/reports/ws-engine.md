# Report: ws-engine (dbt + rules engine)

Branch `feat/ws-engine` (from `main` @ 5a6713d). Author: Claude Opus 5.5.

## What was done

| Module | What it does |
|---|---|
| `backend/dbt/` | dbt-duckdb project. Source `raw_events`. `stg_events` (view) adds the local `day` via `timezone(var('tz'), …)`, using `end_ts` for end-anchored kinds (passed as var `end_anchored_kinds`, **generated from `METRIC_KINDS`** at runtime, so no divergent list is hard-coded). `daily_metrics` (table): `day, kind, unit, sum, avg, min, max, count`, grain `(day, kind)`. dbt tests: `not_null` on every column plus a local generic `unique_combination(day, kind)` test (no `dbt_utils`, so no package download). Telemetry is off (`flags.send_anonymous_usage_stats: false` and `--no-send-anonymous-usage-stats`). |
| `engine/dbt_runner.py` | `DbtRunner.run()` runs `dbt build` **in-process** (`dbtRunner().invoke`), with the profile, target and logs in a private temp dir (reused across runs for partial parsing, removed via `weakref.finalize`). Profile points at `db.path` with **`keep_open: false`** and the cached dbt-duckdb environment is closed afterwards: without this, dbt-duckdb keeps the DuckDB file open and locked after the run (verified, and covered by a test). Global `threading.Lock` around invocations (dbt has global state). The timezone is validated (regex + `ZoneInfo`) before it reaches SQL; the macro also quotes it. Failures raise `DbtError` with a one-line, user-safe message. |
| `engine/rules.py` | Pydantic models for the full §7 schema, all `extra="forbid"` and frozen. `Condition` is a callable-discriminated union (comparison / all / any / not). YAML goes through a `SafeLoader` subclass that caps nesting while composing (≤ 24), then a graph check rejects recursive aliases and duplicate keys and caps alias-expanded size (≤ 50k nodes) and depth. Text ≤ 200 KB. Cross-reference checks: unique ids per section; stat refs in titles, xp, buff effects, quests and achievements; streak refs in achievements; duplicate effect stats; reason placeholders; duplicate weekdays. Errors are path-prefixed and human-readable (`stats[0].inputs[0].target: must be > 0`, `…wieght: unknown key (did you mean 'weight'?)`, `yaml: line 2: duplicate key 'version' (first defined on line 1)`). |
| `engine/evaluator.py` | Pure functions: `evaluate(rules, metrics, today)` walks days in ascending order in the §7 order (XP rules → quests → buffs → stats → streaks → achievements → level/title). Window means over days with data, weighted inputs with `missing: zero/skip`, buff multipliers, clamp 0..100, levelling `round(base*growth^(n-1))`, per-stat XP/levels, quest XP, streak current/best/active_today, achievements (unlock day, progress, one-time XP, fixpoint for level criteria), titles (first match, `top_stat`), `delta_7d`, reason templating. Today is included. |
| `engine/explain.py`, `engine/fmt.py` | Plain-language bullets for `StatBreakdown.explanation`, e.g. "Sleep 5h 10m vs target 8h → 65% of this input", "Debuff Sleep Deprived: ×0.8 (Slept 5h 10m (< 6h))", "7-day average pulled down by 2 day(s) without Sleep data (counted as 0)", "4 of the last 7 days had no data and are left out of the average", "Biggest opportunity: Workout (0% of target)", "Up 5.2 vs 7 days ago". |
| `engine/service.py` | `create_game_service(db, rules_path, timezone, character_name=None)` (signature unchanged) → `EngineGameService` (extra keyword-only `clock=` for tests). `recompute()` holds `db.lock`, runs dbt with no connection open, reads `daily_metrics`, evaluates, then **replaces every `game_*` table inside one DuckDB transaction** (rollback on error, tested by crashing mid-write). Tables: `game_meta` (rules snapshot + hash, computed_at), `game_character_daily`, `game_stat_daily` (with a JSON `detail` holding inputs, modifiers and explanation), `game_buffs_daily`, `game_quests_daily`, `game_streaks_daily`, `game_xp_ledger`, `game_achievements`. Reads use the **rules snapshot that produced the tables**, so editing the file on disk without recomputing never mixes old numbers with new metadata. Before the first recompute, every method returns a valid zero state. `save_rules` validates, writes atomically (temp file in the same dir, `fsync`, `os.replace`), then recomputes. |
| `config/rules.yaml` | Heavily commented defaults that teach editing: 5 stats (STR, VIT, INT, FOCUS, ENV per §7), 8 XP rules, 8 buffs/debuffs (`sleep_deprived`, `well_rested`, `stuffy_air`, `in_the_zone`, `couch_potato` (yesterday < 3k steps and no workout), `runners_high`, `doomscrolling`, `good_vibes`), 9 daily quests, 4 streaks, 14 achievements (all 5 criterion forms), a 15-step title ladder. |

## How to run / test

```bash
cd backend && uv sync
uv run pytest tests/engine            # 154 engine tests, ~13 s (dbt integration included)
uv run pytest tests/engine -m slow    # only the dbt/service/performance ones
```
The `slow` marker is registered in `tests/engine/conftest.py` and **runs in the default suite**.
Performance (`test_performance.py`): 1 year, 100,375 synthetic events, Europe/Warsaw:
**cold recompute 2.2 s, warm 0.7 s** (limit 10 s).

Manual use:
```python
from statquest.engine.service import create_game_service
svc = create_game_service(db, Path("data/rules.yaml"), "Europe/Warsaw")
svc.recompute(); svc.character(); svc.stat_breakdown("VIT").explanation
```

## Compatibility check (deliverable 1)
duckdb **2.0.1** + dbt-core **1.12.8** + dbt-duckdb **1.11.1** (as locked) work together in-process:
`run`/`build` succeed, ICU `timezone()` works, cold build ≈ 1 s, warm ≈ 0.3 s. **No constraint added.**
The one gotcha (dbt-duckdb's default `keep_open: true` keeps the file locked after the run) is handled in the
generated profile and by an explicit cleanup, with a regression test that a different-config connection and a
second process can open the file afterwards.

## Deviations / decisions (and why)
* **`{target_hm}` reason placeholder** added (a superset of §7), so the defaults can say "(< 6h)". Unknown placeholders are rejected.
  Filed in the proposal.
* Semantics §7 leaves open (quests need data to complete, streak `current` up to yesterday, title fallback "Novice",
  `delta_7d` baseline 0, …) are listed in `.agents/proposals/ws-engine-rules-semantics.md`.
* `StatInput.weight` is the **normalised** weight (share of the stat's total weight), which is more useful in the UI than the raw number.
* Days after the last computed day (e.g. after midnight before the next recompute): `character`/`stat_breakdown` carry the last
  computed state forward (`xp_today = 0`, no buffs; the breakdown says "Showing the last computed day (…)"). Days before
  tracking began return the zero state.
* The rules file being missing or invalid at recompute gives `ok=False` with `error="rules are invalid: …"`; the previous game
  state stays readable.

## Dependencies added
None.

## Proposals filed
* `.agents/proposals/ws-engine-rules-semantics.md`: documentation-only additions to §7 (see above).

## Notes for other workstreams / known gaps
* **ws-devops-docs (Docker):** the dbt project is located at `Path(statquest/engine/dbt_runner.py).parents[2] / "dbt"`, i.e.
  `backend/dbt` next to the `statquest` package. The image must copy `backend/dbt/` alongside `backend/statquest/` (the wheel
  does not include it). `EngineGameService(..., dbt_project_dir=...)` can override it.
* **ws-core:** `recompute()` acquires `db.lock` itself (RLock, so calling it while holding the lock is fine), but it must **not** be
  called from a thread that has a `db.connect()` connection open at that moment, since dbt opens its own connection. `Health.last_recompute_at`
  is not part of `GameService`, so core should record `RecomputeResult.finished_at`; it is also stored in `game_meta.computed_at`.
  `create_game_service` raises `ValueError` for an invalid timezone.
* dbt logs go to the private temp dir (rotated by dbt, removed at exit); they contain SQL but no event values.
* Achievement XP doesn't grant stat XP (achievements have no `stat` field in §7).

## Rules cookbook (for the docs)

**Add a stat.** Append to `stats:` with a 2–16 char upper-case id and at least one input:
```yaml
- id: ZEN
  name: Zen
  icon: "🧘"
  window_days: 14                 # smoother: average over 2 weeks
  inputs:
    - {metric: custom.meditation, target: 20, weight: 2}          # minutes; logged manually
    - {metric: mood, field: avg, target: 4, weight: 1, missing: skip}
```
Then reference `ZEN` from XP rules, quests, buff effects or titles.

**Track something the catalogue doesn't have.** Log it as `custom.<name>` (manual entry or webhook) and use that kind anywhere a metric is expected.

**Stop a stat from being capped by data you don't collect.** Set that input to `missing: skip` (or delete it). With `missing: zero`, every day without that metric scores 0 for it.

**Lower is better.** `direction: lower_is_better` gives 1.0 at or below the target and `target/value` above it (CO2, resting HR, screen time).

**A debuff based on yesterday.** Use `offset_days: 1`:
```yaml
- id: late_night_coding
  name: Night Owl
  kind: debuff
  when: {metric: coding_time, op: ">", value: 300, offset_days: 1}
  effects: [{stat: VIT, multiplier: 0.9}]
  reason: "Coded {value_hm} yesterday"
```

**Combine conditions.** `all`, `any`, `not` nest freely:
```yaml
when:
  any:
    - {metric: sleep, op: "<", value: 360}
    - all:
        - {metric: co2, field: avg, op: ">", value: 1200}
        - not: {metric: workout, op: ">", value: 0}
```

**Treat "no data" as true.** `missing: true` on a comparison (e.g. "no screen time logged" counts as a light day).

**Weekday-only quest.**
```yaml
- {id: standup_walk, title: "Walk 3,000 steps before noon… or at all", metric: steps, op: ">=", target: 3000,
   xp: 20, weekdays: [mon, tue, wed, thu, fri]}
```

**Achievement types.**
```yaml
criterion: {total: {metric: distance, gte: 100000}}            # all-time sum
criterion: {total: {metric: workout, field: count, gte: 50}}   # 50 workouts logged
criterion: {streak: {id: well_rested, gte: 30}}                # best streak (id from streaks:)
criterion: {level: {gte: 25}}
criterion: {stat: {id: FOCUS, gte: 90}}                         # reached on any day
criterion: {days: {when: {metric: mood, field: avg, op: ">=", value: 4}, gte: 100}}
```

**Make levelling slower or faster.** `leveling.base_xp` sets the cost of level 2; `growth` (≥ 1) sets how fast it ramps up
(1.15 = each level costs 15% more). Recompute and the whole history is re-levelled.

**Titles.** The first match from the top wins, so order them from rarest to most common and end with `{min_level: 1, title: …}`.

**Reason placeholders.** `{value}`, `{value_hm}` (minutes as "5h 10m"), `{target}`, `{target_hm}`, `{metric}`, all taken from the
first comparison in `when`.

**Errors.** Every error names its location, for example `quests[3].weekdays[0]: must be one of 'mon', 'tue', … (got 'monday')`.
Unknown keys suggest the closest valid one.

## Final check run

```
$ cd backend && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
Checked 96 packages in 9ms
All checks passed!
25 files already formatted
Success: no issues found in 14 source files
============================= 168 passed in 15.18s =============================
$ gitleaks detect --no-banner --redact
INF no leaks found
```
(168 = 14 existing contract tests + 154 engine tests; no frontend changes.)

---

## Fix round 1 (after reviews by Codex and the orchestrator)

Branch rebased onto `main` (contract files untouched, exactly as on main). The interrupted attempt's
`wip/ws-engine-fix-r1` (0de0462) was reviewed, kept where sound, completed and re-committed as clean commits
(`48b766a`, `85ea34b`, `375755b`, `65a82ac`); the "wip" commit itself is not on this branch.

### Required fixes

| # | Finding | Fix | Regression tests |
|---|---|---|---|
| 1 | Save/recompute race; "saved but not applied" looked like success | `save_rules` validates, then holds `db.lock` across `os.replace` **and** the rebuild, which applies exactly the saved text. A failed rebuild raises `RulesApplyError(RuntimeError)` with `rules saved but recompute failed: …` (never `RulesValidationError`, so core answers 500, not `valid=True`). | `test_save_rules_reports_saved_but_not_applied`, `test_concurrent_saves_do_not_interleave` (A paused inside its rebuild; B blocks before replacing the file; rebuilds apply Alpha then Bravo) |
| 2 | dbt could run next to a live connection of the same thread (RLock reentrancy) | `lock_held_by_current_thread()` (uses `RLock._is_owned()`, the API `threading.Condition` relies on; fallback parses `owner=` from the lock's repr; unknown → False). `recompute()` inside `with db.connect()` returns `ok=False, error="recompute refused: …"` without running dbt; `save_rules()` there raises `RuntimeError("rules not saved: …")` and writes nothing. Other threads still just wait. | `test_recompute_inside_an_open_connection_is_refused`, `test_save_rules_inside_an_open_connection_writes_nothing`, `test_recompute_from_another_thread_waits_for_the_lock`, `test_lock_held_by_current_thread`, `…_fallback_uses_repr` |
| 3 | Validation raised / accepted loose types / repeated `<<` | Constructor crashes (`!!int nope`, `!!binary`, …) become `yaml: line N: cannot read …`; timestamps are kept as text (no date ever needed), so unquoted `2026-02-30` is a string; unpaired surrogates are a `yaml: line N` error; `parse_rules` maps any unexpected exception to a `RulesValidationError`. Models use pydantic `strict=True` (ints still accepted for floats), plus an explicit bool guard on `version`. A second `<<` in one mapping is a duplicate key. Aliased subtrees now use the same depth convention as inline ones (Codex minor). | `test_malformed_and_loosely_typed_scalars_are_errors` (11 cases), `test_unquoted_impossible_date_does_not_crash`, `test_unpaired_surrogate_is_an_error`, `test_repeated_merge_keys_are_rejected`, `test_single_merge_key_with_a_list_is_allowed`, `test_aliased_subtree_depth_matches_inline_depth`, `test_validation_never_raises` (13 hostile inputs) |
| 4 | Day-specific reads were stale for days without rows | Reads go through one day view. Stored rows are used only for computed days whose "incomplete today" status is unchanged; days before tracking are the zero state (title by first match → "Novice" unless a `min_level: 1` non-`top_stat` title exists); any other day (after the last computed day, or yesterday's rows after midnight before the next recompute) is **evaluated on the fly** from the stored daily metrics and the snapshot rules, outside the lock, cached per (rules hash, computed_at, today, day). Streak current/active, buffs, modifiers, stat windows, quests and titles therefore follow §7.1 for any day. Far-future requests are evaluated up to a 400-day horizon and extrapolated (only streak runs can still change). | `test_day_after_last_computed_day_continues_streaks` (current=1 the next day), `test_future_day_buffs_and_modifiers_agree`, `test_title_on_a_day_before_tracking_uses_first_match`, `test_incomplete_today_is_reevaluated_after_midnight`, updated `test_future_day_carries_last_state_forward` |
| 5 | Thresholds and leveling | `MAX_LEVEL = 1000` (matches the rules' caps): exact XP for the next level → that level with 0 into it. Level cost rounds half up (2.5 → 3) and is ≥ 1. `floor(value/per)` absorbs only float noise (relative 1e-12: `0.7+0.1` per `0.1` = 8, `0.9999999995` per 1 = 0); the cap (`daily_cap`, hard cap 10⁹ per rule-day) is applied before multiplying, `inf`/NaN handled, `per ≥ 1e-6`. `==`/`<=`/`>=` use relative 1e-9 (`1e-10 == 0` is false); `<`/`>` are strict. The evaluator keeps full precision (stat values, scores, deltas, achievement progress, titles); rounding happens only when rows are persisted/served. | `test_level_boundary_exact_xp_levels_up_with_zero_into_it`, `test_level_cost_rounds_half_up`, `test_xp_for_rule_precision_and_overflow` (8 cases), `test_compare_tolerance_is_relative_and_strict_ops_stay_strict` (12 cases), `test_stat_achievement_uses_unrounded_value` (79.998 does not unlock ≥ 80), `test_quest_and_buff_thresholds_use_tolerance`, `test_title_respects_min_level_and_falls_back_to_novice` |
| 6 | Decision 0005 (incomplete today) | On the clock's current day, inputs without data are skipped whatever `missing` says (explanation: "No Workout data yet today → ignored until it arrives"); a stat with no data today is left out of today's window. Past days keep `missing`. After midnight the day is re-evaluated as a past day (see #4). | `test_today_inputs_without_data_are_skipped` (no morning sag, delta 0), `test_today_without_any_stat_data_keeps_the_previous_window`, `test_default_rules_stats_do_not_drop_in_the_morning` |
| 7 | No morning buff | `config/rules.yaml`: `momentum` (yesterday's workout ≥ 30 min, `offset_days: 1` → STR ×1.05, VIT ×1.05). Header comment explains the incomplete-day rule. | `test_default_momentum_buff_is_active_in_the_morning_with_sleep_deprived` |
| 8 | Decision 0006 | `game_buffs_daily` stores `kind`; `HistoryDay.buff_kinds` maps every id in `buffs` to `buff`/`debuff`. | `test_history_reports_buff_kinds` |

### Optional: progression pacing
`leveling.growth` 1.15 → **1.2** (documented in the file): level 10 at ~2,100 XP, level 20 at ~15,500, level 30 at ~98,000.
At the demo's ~360 XP/day that is L24 after 90 days (was L29) and the top title (L30) after roughly 9 months instead of
~3.5. The old comment's "level 10 at ~2,000 XP" was also wrong for 1.15 (1,678). The cookbook's "1.15 = each level costs 15%
more" above remains a valid example; the default is now 1.2.

### Not addressed (open)
- **Core test incompatible with the real engine:** `tests/api/test_api.py::test_engine_connector_and_token_fallback`
  (ws-core-owned) builds the app without an injected `game_service` and expects HTTP 503 "engine unavailable", which only
  happens while `create_game_service` is the stub raising `NotImplementedError`. With the engine on this branch it returns
  200, so this test fails on the rebased branch (and will on `integration` once both are merged) independent of this fix
  round. Fix belongs to ws-core: inject `NullGameService()` (or a fake) in that test. I did not touch it (not my path).
- Codex minor: custom kinds logged in two units on one day are summed under one unit. That is a catalogue/contract policy
  question (units of `custom.*` kinds) for the contract owner; no change here.
- On-the-fly day views cost one full evaluation (≈ the evaluate part of a warm recompute, well under 1 s for a year) the
  first time a day without valid rows is read after each recompute; results are cached.

### Final check run (fix round 1)

```
$ cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
All checks passed!
39 files already formatted
Success: no issues found in 26 source files
FAILED tests/api/test_api.py::test_engine_connector_and_token_fallback   (ws-core test expecting the engine stub, see above)
1 failed, 313 passed, 2 warnings
$ uv run pytest tests/engine            -> 228 passed
$ uv run pytest -s tests/engine/test_performance.py
1 year: 100375 events, cold 2.12s, warm 0.70s
$ gitleaks detect --no-banner --redact
INF no leaks found
```
