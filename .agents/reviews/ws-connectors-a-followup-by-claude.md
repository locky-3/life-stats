# Review: ws-connectors-a-followup by claude (round 2)

Reviewed head: `9d1fbcf` (`feat/ws-connectors-a-followup`, rebased on `main` @ `193d263`).

## Round 1

I reviewed `e9b9afc` and requested changes for one blocker. **B1:** the first-sync short night
(`{today}:sleep`, under 6 h) was overwritten by the seeded night on the next scheduled pull, 15 minutes
later. The `sleep_deprived` debuff then disappeared on about 50 of 60 install days. The demonstration
test `test_install_day_short_night_survives_the_next_scheduled_pull` was committed as
`xfail(strict=True)`. The minor findings were: m1, the 30-day simulation never crossed DST; m2, the test
depended on a seeded rest day with no comment saying so. The nit n1 asked for `mock.md` updates.

## Summary of the fix

`MockConnector.pull` (`backend/statquest/connectors/mock/__init__.py:200-214`) works out the short
night's wake time on the first sync: `min(local midnight + 4 elapsed h, now)`. It stores that time as
`install_sleep_end` in connector state. Later pulls reuse it only while the stored wake falls on
today's local date. With the seeded `short_minutes` for that day, they rebuild the same event: same
`ts`, `end_ts`, value and ID `{day}:sleep`. After local midnight the key is no longer carried over, and
the next pull that regenerates the install day writes the seeded night back under the same ID. The
workout guarantee still applies only to the first sync. This is a sound, minimal design. The guarantee
is a single event for a single day, so nothing can build up.

**B1 is fixed.** The round-1 test now runs without `xfail`. It also checks that the event is identical
and is emitted again, and it adds a 02:00 install on the Warsaw DST day.

## Check results (run by me, uv in `backend/`, offline)

| Check | Result |
| --- | --- |
| `uv sync --offline --locked` | ok |
| `ruff check .` | All checks passed! |
| `ruff format --check .` | 52 files already formatted |
| `mypy` | Success: no issues found in 33 source files |
| `pytest` (author head `9d1fbcf`) | 229 passed, 2 warnings |
| `pytest` (with my added test) | 230 passed, 2 warnings |
| `gitleaks detect --no-banner --redact` | no leaks found |
| `git diff --check main...HEAD` | clean |

Scope: `git diff --stat main...feat/ws-connectors-a-followup` touches only the mock connector, its tests,
`docs/connectors/{github,mock,wakatime}.md`, the report and this review. All of these are paths owned
by ws-connectors-a. There are no changes to contracts, schemas or dependencies.

## Verification (my own simulations)

All simulations follow the runner's semantics: `since` is the start of the previous successful pull
(`storage.last_pull_started_at`), the returned state is persisted, and events are upserted by
`source_event_id`. Every pull also asserted that no event is in the future and that event IDs are unique
within the pull.

1. **Install-day short night stays all day.** I ran 60 consecutive install days, each installed at
   10:00 Europe/Warsaw with 15-minute pulls until 23:59. The stored `{day}:sleep` stayed under 6 h and
   identical to the first-sync event on **60/60** days. The orchestrator's spot check found the same
   result.
2. **Seeded history resumes after the install day.** I ran 30-day runs with 15-minute pulls:
   Warsaw from 2026-10-10 (crosses Oct 25 DST), New York from 2026-10-20 (crosses Nov 1 DST), and Warsaw
   from 2026-03-15 (crosses Mar 29 DST). Every completed night, including the install night, ends
   identical to a fresh 90-day pull. `install_sleep_end` is gone from the state by the end.
3. **No workout build-up.** Live workout days were 14 vs 15 fresh (Warsaw, October), 12 vs 13 (New York)
   and 11 vs 12 (Warsaw, March). There are no workout days in the live history that a fresh pull lacks.
   The one-day difference is the fresh pull's own guaranteed workout on the final day.
4. **Install late in the evening (23:50, 30 days), with pulls into the next day.** The first sync ends
   the short night at 04:00. After midnight, the next pull (`since` is the install day) restores the
   seeded install-day night under the same ID and drops the state key. The next day's sleep appears once
   it has ended. The 5 install nights that stay under 6 h are seeded short nights. This matches
   `mock.md`.
5. **Install before 04:00 on the DST day** (01:30, 2026-10-25 Warsaw). The night runs from 19:56 to 01:30
   (334 min) and stays stable all day, through the repeated hour.
6. **Connector state lost mid-day while `since` is still set.** No stored wake remains, so the seeded
   night replaces the short night (437 min). This degrades gracefully: there is no crash and no
   duplicate, and the first-sync guarantee is lost, which is expected. See note m1.
7. **Timezone change between pulls** (Warsaw → London, Tokyo or New York, 2 h after a 09:00 install).
   - London: the stored wake (02:00Z) is still today in the new zone, so the short night is kept.
   - New York: the stored wake falls on the previous local date, so the seeded night is used.
   - Tokyo: the night is kept until local midnight in Tokyo, then the seeded night is restored.

   No future events appear and nothing crashes. Day-based IDs from the old zone can remain after a
   zone change, but that is true of every mock event and did not start with this change.
8. **Stable IDs.** Sleep uses `{day}:sleep`. The forced and the seeded workout share
   `at(16|18, 30)` and therefore the same ID. Pulls repeated at the same instant return identical events.
9. **Docs.** `docs/connectors/mock.md` now describes the behaviour accurately: a night under six hours
   that ends four elapsed hours after local midnight, or at sync time if that comes first. It is the same
   entry all day, and the seeded sleep comes back under the same ID after midnight. The workout guarantee
   applies only to the first sync. The `github.md` and `wakatime.md` edits were already accurate in
   round 1.
10. **Tests.** The round-1 minors are addressed. The 30-day test now runs in Europe/Warsaw across the
    Oct 25 repeated hour (721 elapsed hourly pulls). It asserts that no events are in the future and that
    all 30 completed nights equal a fresh pull. The `bounded` test only excludes `install_sleep_end`
    from the state comparison, which is justified. No test was skipped or weakened.

### Test added on this branch

`test_install_day_short_night_lasts_all_day_and_reverts_to_the_seed_after_midnight` (commit `97f49e3`).
It covers an install at 10:00, then pulls at +15 min and 23:50: the short night is identical in each.
A pull at 00:05 the next day then finds the key dropped and the install-day night equal to the seeded
one (≥ 6 h). It passes on the author's code and locks in the all-day and after-midnight behaviour, which
the original test checked only at +15 min.

## Findings

### Blocker / major

None.

### Minor (suggestions, not required)

- m1. Interaction with decision 0012, not this branch's code. 0012 deletes the mock rows and
  `connector_state`. If its implementation keeps the mock's `ok` rows in `sync_runs`, then turning demo
  mode back on later passes a non-null `since` with an empty state. The mock then treats that pull as
  incremental: it skips the first-sync guarantees, re-anchors `fitness_peak` to today, and backfills
  only from the old `since` date instead of 90 days. The ws-core 0012 follow-up should also delete the
  mock's `sync_runs`, or otherwise make `since` `None`, so the re-enabled demo gets a real first sync.

### Nit

- n1. `install_sleep_end` is checked with `wake.astimezone(zone).date() == today`, but nothing checks
  that it is ≤ `now`. This can only matter if the state is edited by hand or the clock moves backwards,
  and the `(end_ts or ts) <= now` filter already drops such an event. No change needed.

VERDICT: APPROVE
