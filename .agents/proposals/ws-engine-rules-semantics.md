# Proposal (ws-engine): pin down rules semantics in CONTRACTS.md §7

Status: open. ws-engine already implements everything below against the current contract;
nothing here blocks another workstream. Accepting it only means copying these lines into §7
so the docs, the frontend and the engine say the same thing.

## Problem
§7 leaves several behaviours open. The engine had to choose, and the frontend
(how it renders streaks, quests and stats) and the docs should describe the same choices.

## Proposed additions to §7

1. **Extra reason placeholder `{target_hm}`** (a superset of the current list): the comparison's
   `value` formatted as hours/minutes ("6h"), so reasons can read "Slept 5h 10m (< 6h)".
   Unknown placeholders are validation errors (`buffs[i].reason: unknown placeholder {x}`).
   The placeholders come from the **first comparison** of `when` (depth-first). Without `reason`,
   an automatic one is generated, e.g. "Sleep 5h 10m < 6h".
2. **"Day with data" for a stat** = a day on which at least one of its inputs has a daily metric.
   Window means use only those days. Within a day with data, a missing `missing: zero` input scores 0,
   and a missing `missing: skip` input is dropped and the remaining weights are renormalised.
3. **Quests** need data to complete: a quest whose metric has no data that day is not completed,
   even for `<`/`<=` targets. `progress` is then 0. Quests not scheduled that weekday are not listed.
4. **Streaks:** `current` = consecutive days up to and including **yesterday** (relative to the requested
   day); `active_today` = the condition holds on the requested day; `best` includes the requested day's run.
   The `streak` achievement criterion uses `best`.
5. **Achievements:** `total` = cumulative sum of the daily `field` value; `stat` = the stat's value on any
   day so far; `level` is evaluated after the day's XP rules and quests, and the check is repeated
   until nothing changes, so achievement XP can unlock a level achievement on the same day.
   `progress` = current/goal clamped to 0..1 (1 once unlocked).
6. **Titles:** `top_stat` matches when that stat's value equals the day's highest stat value (ties match)
   and that value is > 0. If no title matches, the title is "Novice".
7. **delta_7d** uses 0 for days before tracking started.
8. **Day range:** from the first day with data through `max(today, last day with data)`. Data dated more
   than 31 days after today (bad device clocks) is ignored.
9. **XP rules:** `floor(value / per) * xp` (negative values give 0), then `daily_cap`.
10. **Comparisons** `==`, `<=`, `>=` tolerate float noise (relative 1e-9).
11. **Validation limits:** text ≤ 200 KB, nesting ≤ 24 levels (after alias expansion), ≤ 50,000 nodes after
    alias expansion, no recursive aliases, no duplicate keys, list caps per section (e.g. ≤ 32 stats).

## Impact
* ws-frontend: show `current` (+1 when `active_today`) for streaks. Nothing else changes.
* ws-devops-docs: can lift the "rules cookbook" from `.agents/reports/ws-engine.md` plus these points.
* ws-core: none.
