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

**Numbers: exact rules and limits** (CONTRACTS §7.1 items 9–10, decision 0011). Inside these limits every formula is exact;
outside them the result is clamped as stated (no error, no overflow).

| What | Rule | Example |
|---|---|---|
| `version` | the whole number `1` (`1.0` is an error) | `version: 1` |
| XP rule units | `floor(value / per + 1e-9)`: the quotient of the decimal numbers as written, plus a fixed absolute 10^-9 so float sums keep their unit | 0.7 + 0.1 per 0.1 → 8 units; 99,999,999.99995 steps per 1 → 99,999,999 units; 0.3 per 0.1 → 3 |
| `per` | at least 0.000001 (`1e-6`), at most 10^12; smaller is a validation error | `per: 0.5` |
| XP per rule per day | `units × xp`, then `daily_cap`, and never more than 10^12 | `per: 0.000001, xp: 1000`, value 2 → 2,000,000,000 XP |
| Level cost | `round(base_xp × growth^(n−1))`, half up, at least 1, exact up to 10^15 and 10^15 above that | base 100, growth 1.15: 100, 115, 132, 152; base 1, growth 2: level 50 costs 562,949,953,421,312, level 51+ costs 10^15 |
| Highest level | 1000 (character and stats); at 1000 progress shows `0 / 0` while total XP keeps counting | base 1, growth 1: 999 XP = level 1000 |
| `==`, `<=`, `>=` | equal within a relative 10^-9 (float noise) | 360.00000004 `<=` 360 holds |
| `!=` | exactly `not ==` (same tolerance) | 100.00000001 `!=` 100 is false |
| `<`, `>` | strict | 359.9999999 `<` 360 holds |

**Incomplete today.** On the current day an input without data yet is ignored (whatever `missing` says), and a stat none of whose
inputs has data yet keeps the window over the previous days: a 7-day stat shows the 7 days before today, a 1-day stat shows
yesterday's value. Once the day is over it is scored with the configured `missing` (the next recompute, or any read after
midnight, uses those past-day rules).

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

## Fix round 2 (after the Codex round-2 review)

Branch rebased onto `main` (now including decision 0011 and decision 0012; contract and decision files exactly as on
main). Three fix commits plus this report. Only ws-engine paths changed: `backend/statquest/engine/**`,
`backend/tests/engine/**`, `config/rules.yaml`, this report.

### Required fixes

| # | Finding | Fix | Regression tests |
|---|---|---|---|
| 1 | Morning reset: an empty today took a window slot, so a 1-day stat went to 0 | On the current day, a stat with no input data has its window shifted to the previous `window_days` days (`StatDayResult.window_excludes_today`); today no longer occupies a calendar slot. Explanation: "STR shows yesterday's score until today's data arrives". Past days unchanged. | `test_one_day_window_keeps_yesterday_when_today_has_no_data_yet` (reviewer's case: 100 yesterday → 100 today, not 0; 0 once it is a past day), `test_today_without_data_does_not_take_a_calendar_slot` (3-day window = days 1–3, not 2–4) |
| 2 | Failed rebuild mixed generations; a paused reader repopulated the cache | A **generation** = one successful recompute: `game_meta.generation` (uuid) + rules snapshot + rows + `game_daily_metrics`, a copy of the exact `daily_metrics` it evaluated, written in the same transaction. On-the-fly reads evaluate only that copy, never live `daily_metrics` (which a failed rebuild may already have replaced). The cache holds evaluations keyed by `(generation, today, through)`; an `_epoch` counter is bumped (and the cache cleared) at the end of every recompute, success or failure, and a read publishes only if the epoch it planned under is still current. | `test_paused_reader_never_publishes_an_old_generation[rebuild_fails=True/False]` (the reviewer's scenario made deterministic: the reader pauses inside evaluation via a patched `evaluate`; a 35-min workout arrives; dbt commits; the game write fails / succeeds; the reader resumes → it answers from its own generation, the cache stays empty, and the existing service equals a fresh service for tomorrow's buffs, character and breakdown), `test_failed_rebuild_keeps_fallback_reads_on_the_last_good_generation` |
| 3 | `/history` vs `character(day)` disagreed after midnight; the 400-day shortcut dropped late achievement XP | **Consistency:** stored rows answer only while the clock's today equals the recompute's today. Otherwise (after midnight, before the next recompute) `history()`, `achievements()` and every single-day read (`character`, `stat_breakdown`, `buffs`, `quests`) use the **same** cached evaluation of the generation with the clock's today, i.e. exactly what a recompute now would store; days after the natural range extend that evaluation to the day. **Shortcut removed, made exact:** `evaluate()` iterates lazily; once 400 days have passed without data (beyond every window ≤ 365 and offset ≤ 366), only streak runs and `days` counters change, so it jumps straight to the next day a `streak`/`days` achievement can unlock (computed from the counters), evaluates that day in full (achievement XP, level cascade, titles), and continues; the requested day is always evaluated in full. `fast_forward=False` evaluates every day; tests compare both. Data dated > 31 days after today is now also ignored inside an extended range (§7.1 item 8). | `test_history_and_day_reads_agree_after_midnight` (reviewer's case: 100 → 50 in both `/history` and `character(day)`; every day of the range matches level, XP, xp_today, stats and buffs; a recompute afterwards stores exactly what was served, incl. achievements and quests), `test_xp_from_late_streak_achievements_is_not_dropped` (reviewer's case: day 500 has 1,000 XP, level 7, streak 500; 9999-12-31 also), `test_far_future_days_match_a_full_day_by_day_evaluation` (10 days from 0 to 1,500, incl. unlock boundaries 449/450/700/703), `test_day_500_includes_the_450_day_streak_achievement`, `test_far_future_day_is_fast`, `test_data_far_after_today_is_ignored_even_inside_an_extended_range` |
| 4 | `version: 1.0` accepted | Before-validator rejects floats (and bools as before): `version: must be the whole number 1, without a decimal point (got 1.0)`. | 3 new cases in `test_malformed_and_loosely_typed_scalars_are_errors` (`1.0`, `1.00`, `1.0e+0`) |
| 5 | Decision 0011 numeric range | **Exact floor:** `floor(value / per)` on the decimal values (each float's shortest round-trip repr, as an exact `Fraction`): 99,999,999.99995 / 1 → 99,999,999; 0.3 / 0.1 → 3; no tolerance. **XP clamp** per rule per day 10^12 (was 10^9): `per: 1e-6, xp: 1000`, value 2 → 2,000,000,000. `per` ≥ 1e-6 (already validated). **Level costs** exact with fractions up to 10^15, clamped above (cached per `(base_xp, growth)` as a cost table + cumulative thresholds; `level_for_xp` is a bisect). **Cap:** level 1000 → `xp_into_level = 0`, `xp_for_next_level = 0` (character and stats). **`!=`** = `not ==` (kept, now tested explicitly). Limits documented in the cookbook (table "Numbers: exact rules and limits") and in `config/rules.yaml` comments. | `test_xp_floor_is_exact_and_clamped_at_10_to_the_12` (8 cases), `test_exact_floor_in_an_evaluation`, `test_not_equal_is_exactly_not_equal`, `test_level_cap_shows_zero_progress` (incl. stat levels), `test_level_cost_is_exact_up_to_10_to_the_15_and_clamped_above` (2^49 exact, 2^50 clamped, 5 × 1.1 = 5.5 → 6) |

### Optional
- **Lock fallback fails closed:** a lock without `_is_owned()` whose repr says `<locked …>` but names no owner now counts as held
  (recompute refused) instead of not held. Unlocked reprs and non-lock objects still give False (existing test kept).
  `test_lock_fallback_fails_closed_when_the_owner_is_unknown`.

### Existing assertions changed (contract amendment, not weakening)
Decision 0011 changed three expected values; each is now the amended §7.1 result:
- `test_level_is_capped`: `(1000, 10**12 - 999, 1)` → `(1000, 0, 0)` (cap shows 0/0).
- `test_level_boundary_exact_xp_levels_up_with_zero_into_it`: `level_for_xp(999, 1, 1)` `(1000, 0, 1)` → `(1000, 0, 0)`; the other
  three boundary assertions are unchanged.
- `test_xp_for_rule_precision_and_overflow`: `0.7 + 0.1` per `0.1` was 8 ("float noise"); the exact floor gives 7, because
  0.7 + 0.1 is 0.7999999999999999. The case stays in the table with the new expectation and comment.
No test was deleted or skipped. The `test_explain` assertion for today without data is unchanged (still emitted).

### Notes
- `game_daily_metrics` is a new engine-owned table (CONTRACTS §3.3: `game_*` tables are engine-internal). It roughly doubles the
  daily-metrics footprint (a year ≈ 5k rows), written in the same transaction as the other game tables.
- On-the-fly cost: one evaluation of the generation per (generation, today, extension day); a year evaluates in ≈ 0.05–0.1 s,
  9999-12-31 in ≈ 0.1 s; repeated reads are cached (max 4 evaluations).
- Still open (contract question, not engine code): the custom-unit normalisation of `custom.*` kinds (Codex minor, round 1 and 2).

### Final check run (fix round 2, rebased on main `b15e0cb`)

```
$ cd backend && uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
All checks passed!
65 files already formatted
Success: no issues found in 38 source files
486 passed, 2 warnings
$ uv run pytest -q -s tests/engine/test_performance.py
1 year: 100375 events, cold 2.40s, warm 0.67s
reads: stored 0.02s, first after midnight 0.09s, cached 0.02s, 9999-12-31 0.07s, +30 days 0.10s
$ gitleaks detect --no-banner --redact
INF no leaks found
$ git diff --check main...HEAD   -> clean
```

## Fix round 2b (decision 0011 amended)

- **XP floor epsilon:** `full_units` is now `floor(value / per + 1e-9)`: the quotient is still computed exactly on the
  decimal values (`Fraction`), then the fixed absolute `FLOOR_EPSILON = 1e-9` is added before flooring. 0.7 + 0.1 per 0.1 → 8;
  99,999,999.99995 per 1 → 99,999,999; negatives → 0; daily_cap, then the 10^12 clamp, apply to the floored units as before.
- **Tests:** `test_xp_for_rule_precision_and_overflow` restores `0.7 + 0.1` per `0.1` → 8 (the fix-round-2 change is reverted).
  New `test_xp_floor_epsilon_cases` (12 cases: the two required values, ±epsilon boundary, two negatives, six cap/clamp
  interplay cases), `test_full_units_epsilon_is_absolute_on_the_quotient`, and `test_exact_floor_in_an_evaluation` also checks
  0.7 + 0.1 per 0.1 = 8 XP end to end. `test_xp_floor_is_exact_and_clamped_at_10_to_the_12` renamed to
  `test_xp_floor_epsilon_and_clamped_at_10_to_the_12`.
- **Expected values changed by the amendment (not weakening):** `2.9999999999999996` per 1 was 2 (exact floor) and is now 3
  (4e-16 short, within the epsilon). The original case `0.9999999995` per 1 → 0 ("a real shortfall") contradicts the amended
  formula (0.9999999995 + 1e-9 ≥ 1); its intent is kept with `0.999999998` per 1 → 0 (2e-9 short), and the new table pins both
  sides of the boundary (`1 − 5e-10` → 1, `1 − 2e-9` → 0).
- Docs: evaluator module/function docstrings, `config/rules.yaml` XP comment and the cookbook "Numbers" table updated.
  Contract files untouched (identical to main).

```
$ cd backend && uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
All checks passed!
65 files already formatted
Success: no issues found in 38 source files
499 passed, 2 warnings
$ gitleaks detect --no-banner --redact
INF no leaks found
```
