# Review: ws-connectors-a-followup by claude

Reviewed head: `e9b9afc` (`feat/ws-connectors-a-followup`), against decision 0009 and the author report.

## Summary

The follow-up solves the problem it was created for. Forced workouts no longer pile up in long-running
demos: in hourly simulations over 30 days, including DST changes, the workout days in the live store match
a fresh 90-day pull, and completed nights return to their seeded values under stable IDs. The doc changes
are accurate.

One regression is blocking. The short-night guarantee now applies only to the first pull, but the next
scheduled pull (15 minutes later) regenerates today's `{day}:sleep` from the seed and overwrites it under
the same ID. When a fresh install happens after the seeded wake time (about 05:00 to 07:30 local), the
`sleep_deprived` debuff is gone after the second sync on most days. The pre-follow-up code forced today's
short night on every pull, so this problem did not exist before. After about 10:30 local the other
default debuffs rarely fire, so the demo usually shows no debuff at all. That breaks the CONTRACTS.md §5
mock requirement "Must produce at least one buff and one debuff in the default rules". It also breaks
the accepted ws-connectors-a criterion (orchestrator review: "a debuff is active *today* … at any time
of day"). Decision 0009 asked for the short night to stay *shown* and only the accumulation to stop. The
sleep never accumulated, because it always used the same ID.

## Check results (run by me, uv in `backend/`, offline)

| Check | Result |
| --- | --- |
| `uv sync --offline --locked` | ok |
| `ruff check .` | All checks passed! |
| `ruff format --check .` | 52 files already formatted |
| `mypy` | Success: no issues found in 33 source files |
| `pytest` (author head) | 224 passed, 2 warnings |
| `pytest` (with my review test) | 224 passed, 4 xfailed, 2 warnings |
| `gitleaks detect --no-banner --redact` | no leaks found |

Scope: `git diff --stat main...feat/ws-connectors-a-followup` touches only
`backend/statquest/connectors/mock/__init__.py`, `backend/tests/connectors/mock/test_mock.py`,
`docs/connectors/{github,mock,wakatime}.md` and the report. All are ws-connectors-a owned paths. No
dependency, contract or schema changes.

## Verification of the requested points

1. **First-sync guarantees.** On `since is None`, the night ending today lasts `short_minutes` (310 to
   345 minutes, under 6 h). It ends at `min(local midnight + 4 h elapsed, now)`, so it is never in the
   future, and the `(end_ts or ts) <= now` filter still applies. The workout yesterday lasts at least
   30 minutes. Pulls with `since` set get neither. I tested installs at 00:00, 02:00, 05:00, 08:00, 14:00
   and 23:00, plus the DST days (Oct 25 and 26 Warsaw); all behave as described. **But the short night
   only lasts until the next pull. See B1.**
2. **Long-running demo.** I simulated a first sync followed by hourly pulls with
   `since = previous pull`, upserted by ID for 30 days, then compared with a fresh pull at the end:
   - Europe/Warsaw from 2026-10-10 (crosses Oct 25 DST): live 14/30 workout days vs fresh 15/30. The only
     difference is the fresh pull's own forced workout on the last day. All 30 completed nights are
     identical except the last one, which is the fresh pull's forced short night.
   - America/New_York from 2026-10-20 (crosses Nov 1 DST): 12/30 vs 13/30, same pattern.
   - Europe/Warsaw from 2026-03-15 (crosses Mar 29 DST): 11/30 vs 12/30, nights identical.
   - UTC from 2026-10-26: 12/30 vs 12/30, nights identical.
   - Warsaw, 15-minute pulls (the real mock interval): same as hourly.

   No extra workout days appear in the live history; the 30/30 accumulation is fixed. Some other
   readings differ between live and fresh (about 24 events). This comes from the pre-existing
   `fitness_peak` anchoring at the first pull, not from this change.
3. **IDs and idempotency.** Sleep stays `{day}:sleep`. The forced and seeded workouts share the start
   time `at(16|18, 30)` and therefore the same ID; `test_guaranteed_workout_uses_the_seeded_workout_id`
   covers this. Repeated pulls produce identical events.
4. **Docs.** The `github.md` note on the hourly 30-day commit-search replay and its quota cost is
   accurate. The `wakatime.md` link now points to the Wakapi README (`github.com/muety/wakapi#readme`)
   instead of the unrelated wiki migration page; that is fine. `mock.md` describes the new behaviour
   accurately, including the replacement of the first night by the seeded one, which is the problem
   in B1.
5. **Tests.** Nothing is skipped or weakened without reason. `test_incremental_is_today_so_far…` now
   leaves out today's sleep before wake time and checks that it shows up later, which is correct
   because the night has not ended. `bounded == fresh` was relaxed to "differ only in today's sleep and
   yesterday's workout", which is correct because the bounded pull is no longer a first sync. The
   midnight and rollover tests now use `since=None`.

## Findings

### Blocker / major

**B1. The install-day short night (and with it the only reliable debuff) is overwritten on the second
sync.** `backend/statquest/connectors/mock/__init__.py:207-211` (`short_sleep_until=now if first_sync and
day == today`) with `:95-101`.

Scenario: a fresh install at 14:00 Europe/Warsaw on 2026-10-01. The first pull stores `2026-10-01:sleep`
with a value of about 316 (under 6 h), and `sleep_deprived` is active. At 14:15 the scheduled pull runs
with `since=14:00`. It regenerates today, the seeded night has already ended, and it upserts
`2026-10-01:sleep` with 437 minutes. The debuff is gone.

How often: I installed at 10:00 on each of 60 consecutive days (Warsaw) and checked the second pull. The
short night was replaced by a night of 6 h or more on **50 of 60** days. Installing before the seeded
wake time only delays the same effect until about 05:00 to 07:30.

The other default debuffs don't cover the gap. `stuffy_air` (CO2 avg > 1000) is only true for "today so
far" until about 10:30. `couch_potato` needs a sick day yesterday, and `doomscrolling` never fires
(screen time ≤ 290). So the demo usually shows no debuff, which violates CONTRACTS §5.

A demonstration test is committed on this branch as
`test_install_day_short_night_survives_the_next_scheduled_pull` (4 parametrised days,
`xfail(strict=True)`; with `--runxfail` it fails with `assert 437.0 < 360`, `443.0`, `505.0`, …).

Suggested fix (author's choice): store the guarantee in `state`, for example `{"short_night":
{"day": "<install day>", "end": "<iso wake>"}}`. Then every pull that regenerates that day emits the same
forced short night with the same `end_ts`, so the event is stable and never flips back. This is still a
single day, so it cannot accumulate, and decision 0009's "later pulls follow the seeded history" still
holds for every other day. Remove the `xfail` marker once it passes.

### Minor (suggestions, not required)

- m1. `test_thirty_days_of_hourly_upserts_follow_seeded_workout_and_sleep_patterns` runs in the default
  `UTC` timezone, so the 30-day simulation never crosses a DST change, although the report says the
  replay covers DST. My Warsaw and New York simulations above show the behaviour is correct, but
  parametrising the test with `Europe/Warsaw` would lock it in.
- m2. `test_workout_guarantee_does_not_change_subsequent_replays` depends on 2026-10-25 being a seeded
  rest day. That is fine for a fixed-date test, but a comment saying so would help the next reader.

### Nit

- n1. `mock.md` should be updated together with B1 (for example, "the install day's short night stays
  for that day").

VERDICT: REQUEST_CHANGES
1. Keep the first-sync short night (sleep ending on the install day, < 6 h) stable across later pulls on that day, so the `sleep_deprived` debuff does not disappear at the next scheduled sync (B1); make `test_install_day_short_night_survives_the_next_scheduled_pull` pass and drop its `xfail`.
