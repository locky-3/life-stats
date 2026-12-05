# Review: ws-connectors-a by orchestrator (Claude Opus 5.5)

Reviewed head: `ae0be5a`. Scope: ownership, contract fit, mock realism (the first thing users see).

## Checks
Author reports ruff/format/mypy/pytest (73)/gitleaks green. The cross-provider reviewer re-runs them independently.
Ownership: `git diff --stat main...feat/ws-connectors-a` touches only owned paths + report + proposal. ✅

## Findings
### Major
1. **mock: gap days are never backfilled.** `MockConnector.pull` uses `start = today` whenever `since` is not None
   (`connectors/mock/__init__.py`, `pull`). If the app is stopped for 3 days and restarted, those days stay empty
   forever: the demo character shows holes and broken streaks. Fix: `start = max(today - 89d, local_date(since))`.
   Add a test (since = 4 days ago → events for each of those days).
2. **mock: "occasional" bad nights are actually every 3rd night** (`short_night = ordinal % 3 == 0`), and great days
   every 6th, both perfectly periodic. With the default rules this gives the sleep debuff ~33% of days and an obviously
   artificial rhythm in the history chart. The brief asks for realistic, occasional bad nights plus a guarantee of one in
   the last 3 days. Fix: draw them from the seeded RNG (≈10–15% of nights, a few clustered), and keep the guarantee
   explicitly (force one short night within the last 3 days relative to *today*, deterministically). The same goes for
   the `fitness` sawtooth (`ordinal % 110`), which resets to 0 abruptly mid-history: use a smooth arc relative to today.

### Minor
3. All mock code is in `__init__.py`. Consider moving it to `generator.py` (readability; not required).

## Proposal decision
`ws-connectors-a-wakatime-auth`: **accepted** (docs/brief wording only; no contract change: same env var
`STATQUEST_WAKATIME_API_KEY`, the connector picks Bearer vs Basic by prefix). See decisions/0002.

VERDICT: REQUEST_CHANGES
1. Backfill all days since the last sync in mock `pull` (bounded to 90 days) + a test.
2. Make short nights / great days RNG-driven and occasional (≈10–15%), with a smooth fitness arc + tests. Deterministic demo guarantee (updated after the integration trial, see ws-engine-by-orchestrator.md): **last night** (sleep ending today) is short (< 6h) so a debuff is active *today*, and **yesterday** had a workout ≥ 30 min (feeds the engine's new `offset_days: 1` buff), so the demo shows a buff and a debuff at any time of day.

---

# Round 2 (orchestrator) — head 0a9183c

Verified the mock fixes by running `MockConnector.pull(None, {})` directly (uv, Python 3.12) in Europe/Warsaw,
America/Los_Angeles and Pacific/Kiritimati:

- ~16.5k events, 18 kinds, ids identical across two pulls (deterministic).
- Sleep ending today: 339 / 339 / 322 min (< 6 h) → `sleep_deprived` available every morning.
- Workout yesterday: 51 / 51 / 46 min (≥ 30) → a yesterday-driven positive buff (engine fix r1, `momentum`) can fire.
- Short nights over 90 days: 11 (was 30) → RNG-driven, no longer periodic.
- Backfill of missed days within 90 days: covered by the author's tests (reviewed, not weakened).

Known, accepted: the mock sleep id changed (timestamp → date based); DBs seeded by the earlier trial may hold
overlapping fictional sleep rows. Fresh installs are unaffected; documented in the report.

VERDICT: APPROVE
