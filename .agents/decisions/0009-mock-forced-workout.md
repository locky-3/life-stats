# 0009 — Demo mock: forced "workout yesterday" accumulates in long-running demos

**Context.** Round-2 Claude review of ws-connectors-a (non-blocking): the mock guarantees a ≥30 min workout
yesterday on every pull. Raw events are only upserted, never deleted, so a demo left running for weeks ends up
with a workout on every day (30/30 in a 30-day hourly simulation vs 17/30 in a fresh pull). This inflates
workout streaks/achievements, but does not break anything.

**Decision.** Merge ws-connectors-a as approved (both reviewers APPROVE). Queue a small follow-up for the author
(Codex) once a slot is free: apply the forced recent-day guarantees only on the first sync (when `since is None`
or no `fitness_peak` state) so later pulls follow the seeded history. Same for the forced short night (shown as a
nap ending at local midnight; prefer a realistic night ending in the early morning when it is already past).
Also: mention in docs that hourly GitHub pulls replay 30 days of commit search; fix the Wakapi doc link.

**Status.** Follow-up queued (branch `feat/ws-connectors-a-followup`), not a v1 blocker.
