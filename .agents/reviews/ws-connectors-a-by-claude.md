# Review: ws-connectors-a by claude (Claude Opus 5.5), round 2

Reviewed head: `0a9183c` (`feat/ws-connectors-a`). Review branch: `review/ws-connectors-a-claude`, recreated
from that head.

## Round 1 (head `ae0be5a`, REQUEST_CHANGES)

Required fixes, each backed by a strict-xfail test:
1. webhook: readings without `id` and `ts` hashed only the raw input, so each day's reading overwrote the previous day's.
2. wakatime: incremental pulls read only today and yesterday, so days between the last sync and yesterday were never fetched.
3. github: the one-day commit-search replay missed commits that reached the default branch later with older committer dates.

The orchestrator also required mock changes: gap backfill, RNG-driven occasional short nights and great days, and a
deterministic demo guarantee (a short night ending today, and a workout of at least 30 minutes yesterday).

## Summary

All four required fixes are in and correct. The three review tests run without `xfail` and pass. Two of them are
stricter than in round 1. The author also addressed most round-1 minors: a clear error for unknown kinds, HTTP 422
mapped to a config error, resumable GitHub search windows under the search quota, WakaTime range-denial handling,
DST pinning tests, and the doc nits. No tests were weakened or skipped. I found no new blocker or major. Two minors
below concern demo realism and a doc link.

## Check results (run by me on `0a9183c`, uv in `backend/`)

| Check | Result |
|---|---|
| `uv sync` | ok |
| `uv run ruff check .` | All checks passed! |
| `uv run ruff format --check .` | 25 files already formatted |
| `uv run mypy` | Success: no issues found in 14 source files |
| `uv run pytest` | 90 passed |
| `gitleaks detect --no-banner --redact` | 146 commits scanned, no leaks found |

Ownership: `git diff --stat main...feat/ws-connectors-a` shows 21 files, all inside the owned connector, test, and doc
paths, plus the report, proposal, and review. ✅ No dependency changes.

## Verification of required fixes

1. **webhook** ✅ `webhook/__init__.py:90-100`: without `id`, the hash covers `entry | {"ts": <receipt ts>}` when `ts`
   is omitted. When `ts` is given, it hashes the raw entry, so retries with an explicit `ts` keep their IDs. The
   `xfail` was removed from `test_identical_readings_without_id_or_ts_on_different_days_are_distinct`, and the test
   passes. The renamed `test_webhook_hashes_canonical_input_with_effective_timestamp` pins the new canonical form
   (with `ts`), checks key-order independence, and checks idempotency for a retry that carries `ts`. The docs say
   clearly that pushes without `id` and `ts` create new events.
2. **wakatime** ✅ `wakatime/__init__.py:214-216`:
   `earliest = max(today − 89d, min(today, local(since).date()) − 1d)`. The review test now has two cases (5 days
   ago and 100 days ago) and asserts the exact set of days covered, which is stricter than round 1. Fetching
   newest-first through `_available_summaries` keeps the same day set. Docs updated.
3. **github** ✅ Commit search replays 30 days before the cursor (`_pending_searches`, `overlap_days=30`), and PR
   searches keep one day. The review test now uses a commit committed 30 days ago, which is stricter than the
   5 days in round 1, at the edge of the window (`cursor − 30d ≤ committed`). The docs explain default-branch
   indexing and committer dates.
4. **mock** ✅
   - Backfill runs from `local(since).date()`, bounded to 90 days. Tested, including the 100-day bound.
   - Short nights (10%) and great days (11%) come from a seeded RNG with a 40% follow-on chance, so they cluster.
   - Fitness follows a cosine arc anchored at `state["fitness_peak"]`, so regenerated days stay stable across pulls.
   - Today's sleep is forced short and ends at local midnight, so the debuff is active all day. Yesterday's workout
     is at least 30 minutes.

   Tests cover DST (Oct 25), midnight, rollover, the 8–18% frequencies, clustering, and the gradual HRV gain.

## Test diff since round 1 (`git diff 9734be7..0a9183c -- backend/tests`)

There are no new `skip` or `xfail` marks. The only assertions removed or relaxed are these, and each is justified:
- `test_webhook_hashes_canonical_input_before_defaults` → it pinned the old buggy behaviour, as round 1 asked.
- github `assert not result.events` on the incremental pull → it now asserts that the two commits are re-emitted,
  which is the point of the 30-day replay.
- mock `any(sleep ≥ 480 in the last 7 nights)` → no rule uses 480. The engine's `well_rested` buff uses ≥ 450, and
  historical non-short nights fall in 420–465 minutes, so examples remain.
- mock `test_a_completed_short_night_is_present_in_the_last_three_days` (days 19–24) → replaced by the stronger
  deterministic guarantee test (days 19, 20, 25, 26, which includes the DST change).
- mock incremental `since` changed from 4 h to 10 min → required, because 4 h earlier is the previous local day,
  which the new backfill correctly includes.

## New-bug hunt

- **Mock rollover, simulated.** I ran 30 days of hourly pulls with `since` set to the previous pull start (as in
  `core/ingestion.py`, `last_pull_started_at`) into an upserting dict, and compared it with a fresh 90-day pull
  using the same `fitness_peak`. The results were identical apart from the workouts noted under Minor 1:
  - no event differed in value or timestamp;
  - no midnight sleep was left behind except today's;
  - every day's sleep returned to its historical value under `{day}:sleep`.
- **Mock sleep ID change** (`{day}:sleep:{ts}` → `{day}:sleep`): `connectors/mock` is on neither `main` nor
  `integration`, so no shipped database holds the old IDs. Fresh installs are unaffected. Only a local trial
  database seeded before this round could show an overlapping fictional sleep row. Wiping it is enough, and the
  report says so.
- **GitHub resumable state.** Pending windows are discarded on a username change or when `end > now`. The cursor
  advances only after every window completes, and PR windows stay contiguous (`pending.end − 1d`). A failed pull
  leaves the state unchanged. Each pull uses a fresh `AsyncClient`, so the response hook does not accumulate. The
  budget check (≥ 10 remaining before opening a window) cannot loop forever. A split costs one request and is
  raised before anything is yielded, so a window never yields partial events twice.
- **WakaTime range denial.** This is classified only for first-page requests (`params is not None`) and only when
  the body mentions range or history plus not allowed, plan, or upgrade, so a scope 403 still maps to an auth error.
  The window shrinks by one day per denial, which bounds retries at about 7 per window. A denial for today still
  raises.
- **Webhook.** The receipt `now` is computed once per request, so identical id-less readings in one batch share an
  ID. That matches round 1, and core's staging dedupes them by `batch_position`. The unknown-kind check now runs
  before the unit check.

## Findings

### Minor (suggestions, not blocking)

1. **mock: in a continuously running demo, every day ends up with a workout.**
   `mock/__init__.py:121-125` guarantees a workout of at least 30 minutes on whichever day is *yesterday*. Storage
   only upserts, and once a day is two days old no pull regenerates it, so each day keeps the workout it was given
   as "yesterday". In my 30-day hourly simulation, 30 of 30 days had a workout in the live store, compared with
   17 of 30 in a fresh backfill. That includes sick days and short nights.

   This follows from the orchestrator's "yesterday always has a workout" requirement together with append-only
   storage, so it is not the author's defect. However, the live history drifts away from the documented Tue/Thu/Sat
   rhythm.

   A possible fix uses the sleep trick: on days that have no workout in the seeded history, emit the forced workout
   under a stable ID such as `{day}:workout`, and regenerate it with `value=0` once the day is no longer yesterday.
   This works with `workout > 0` and `>= 30` conditions, but it adds 0-minute workout rows. Orchestrator's call.
2. **Cross-workstream note: the buff rule this guarantee relies on.** On `feat/ws-engine`, `config/rules.yaml`
   `runners_high` has no `offset_days: 1`, so it is a same-day rule. Yesterday's workout produces the buff today
   only once the engine change mentioned in the orchestrator note lands. Check this at integration.
3. **mock: today's forced short sleep runs from about 18:15–18:50 to 00:00.** It is documented, but timelines show an
   evening nap. Today's HRV and resting HR don't reflect the short night, because they use the RNG flag rather than
   the forced one. This is cosmetic.
4. **github: cost of hourly commit searches.** Every hourly pull now re-searches 30 days of commits, up to 10 pages
   per 1000 commits. That is fine within the quota, and a prolific user just alternates between pending and
   complete pulls. A one-line mention in the docs that hourly pulls re-read the last 30 days would help.
5. **docs/connectors/wakatime.md:26**: the Wakapi link now points to a wiki page about migrating from wakapi.dev to
   self-hosted. That page is not about the WakaTime-compatible API. Wakapi's README section on the WakaTime
   integration would be a better target. I did not verify this link offline.

VERDICT: APPROVE
