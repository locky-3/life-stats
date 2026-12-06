# Review: health-import-kinds (round 1), by Claude

Reviewed `feat/health-import-kinds` @ f2a72ef against `e51f238`. Author: Codex. Follow-up to
`health-range-by-claude.md` (finding 2: a bounded re-import truncated cutover-hour totals of kinds
Shortcuts never sends).

## Gates (`backend/`, worktree `review/health-import-kinds-claude`)

| Gate | Result |
|---|---|
| `uv sync` | ok |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 69 files already formatted |
| `mypy statquest` | no issues in 39 source files |
| `pytest -q` | 588 passed, 2 warnings (httpx/starlette deprecation, FastAPI telemetry) |
| `gitleaks detect --no-banner` (root) | 580 commits scanned, no leaks |

## Findings

No blocking findings.

### Same vocabulary and validation as DELETE (OK)

- Both endpoints now call one helper, `parse_apple_health_kinds` (`api/data.py`): split on `,`,
  strip, every entry must be in `METRIC_KINDS`, otherwise 422 `Unknown metric kind`. `kinds=`,
  `a,,b` and wrong case (`Steps`) give 422; `" steps ,steps"` is accepted. I probed this
  through the API, not only by reading.
- On import the kinds are validated before the upload body is read (tested: the invalid-kinds
  test posts with no file). `kinds` on a non-Apple-Health connector gives 422 with its own message
  (tested for `webhook`; I also probed an invalid value there: still the 422 "only supported" message).
- `since`/`until` checks are unchanged; order of checks is sensible.

### Excluded kinds are untouched (OK)

- `_parse_export` skips a record at the top of the loop when `kind is None` or the kind is not
  selected, before the time filter, before value conversion, before hourly bucketing, before the
  sleep set and before the cutover-hour total. Excluded kinds therefore create no `Event`: no
  insert, no upsert, no replace. The upsert is keyed by `source_event_id`, so with no event emitted
  nothing can overwrite or delete a stored row. Nothing in the import path deletes rows.
- The sleep refactor (`kind = "sleep"` for `ASLEEP` sleep records, anchor `end if workout or
  kind == "sleep"`) is equivalent to the old `kind is None` branch. Non-`ASLEEP` sleep values are
  still skipped. With no `kinds` the loop behaves exactly as before: `selected is None` short-circuits.
- Stale-row semantics of the selected kinds are as documented: hourly totals and sleep sessions are
  recomputed from the filtered samples only; the DELETE-then-import recipe handles that.

### Combined since/until/kinds (OK)

All three filters are ANDed per record (kind first, then `since < anchor <= until`), pre-bucketing,
with the per-kind anchors from the previous round (step start, sleep segment end, workout end).
`test_upload_combines_kinds_with_both_time_bounds` pins a window with `since` in Z and `until` in
+02:00, including samples exactly at `until` and just after, and an excluded sleep inside the window.
An all-excluded or all-outside upload returns `{"accepted": 0}` (probed).

### Recovery test is real (OK, mutation-checked)

`test_overlap_recovery_recomputes_single_count_metrics` runs end to end through the real engine
(`/recompute` runs dbt) via ZIP import, three Shortcuts pushes (aggregate steps, aggregate sleep,
single workout), scoped DELETE, bounded re-import and recompute. I recomputed the numbers by hand:

- Before repair: steps 300 export + 200 Shortcuts = 500/2; sleep 07:45-08:45 merged = 60 + 30 = 90/2;
  workouts 20 + 25 + 25 (Shortcuts duplicate of the second) = 70/3; distance 300/1 and active
  energy 30/1.
- `origin=export&kinds=steps,sleep,workout` deletes 4 rows (hour, session, 2 workouts), leaving
  5 (`events_total == 5`, asserted).
- Re-import `kinds=...&until=cutover` accepts 3 (steps partial hour 100, sleep 30 min segment,
  workout ending exactly at the cutover) giving steps 300/2, sleep 60/2, workout 45/2. Single counting restored.
- Distance and active energy: asserted at 300/1 and 30/1 and, stronger, the raw `raw_events` rows
  are `SELECT *`-compared before and after, so not just totals but identity, value and all columns are unchanged.
- Mutation check: I temporarily set `selected = None` in the importer (filter disabled). Three tests
  fail (`test_upload_filters_kinds_without_time_bounds`, `test_upload_combines_kinds_with_both_time_bounds`,
  the recovery test), so the tests do bite. I restored the file (`git status` clean).
- This also closes my round-1 remark that the sleep and workout seams were only covered by the
  import-filter test and not end to end.

### No regression without parameters (OK)

`import_kinds` defaults to `None` in `PushPayload`; the 588-test suite passes, including the
unbounded imports and the existing export-parser tests. `contracts.py` docstring updated.

### CONTRACTS.md and ADR (OK)

The endpoint table row, the "kinds filter and time filter apply together" bullet, the shared kinds paragraph (whitespace
trimmed, unknown and empty give 422) and the amended recovery bullet ("same `kinds`, `until` = cutover; for
selected kinds a partial hourly total replaces...") all match the code. ADR 0015 amendment is consistent.
The report's recipe (delete `steps,sleep,workout`, re-import the same list) matches the Shortcuts
recipes, which only send steps, sleep and workouts (`docs/macos/apple-health-shortcuts.md` recipes 1-3).

### My earlier nits

- Round-1 finding 2 (cutover-hour distance/energy truncation): **resolved** by this change.
- Round-1 finding 1 (docs): **still open.** `docs/macos/apple-health-shortcuts.md:223-237` still says
  "The API cannot remove Apple Health events today ... until the server offers a range delete", and
  `docs/connectors/apple_health.md` does not mention `since`/`until`/`kinds`/DELETE. This branch changes no docs
  either; `.agents/reports/health-import-kinds.md` is the recipe to be moved into the guide. Must land
  before the feature is announced, otherwise the guide contradicts the API.
- Round-1 nits 3-5 unchanged and still harmless (storage imports `is_shortcut_event`; `since == until` is
  422; error precedence between bad query and missing token).

## Non-blocking findings

1. **Low (docs, carried over)** as above.
2. **Nit** - 422 `Unknown metric kind` does not name the offending entry; for a comma list the caller has to guess.
3. **Nit** - `kinds` accepts any `METRIC_KINDS` entry, including ones the importer never produces (`mood`);
   such a request returns `{"accepted": 0}` rather than 422. Consistent with DELETE, so fine.

VERDICT: APPROVE
