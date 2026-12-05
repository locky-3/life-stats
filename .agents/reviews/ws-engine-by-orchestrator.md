# Review: ws-engine by orchestrator (Claude Opus 5.5)

Reviewed head: `6466ba8`. Method: **integration trial**. A scratch merge of `main + feat/ws-engine + feat/ws-connectors-a`
ran the real mock connector (Europe/Warsaw, 16,449 events / 90 days) through `create_game_service(...).recompute()`
and read every GameService method.

## Result of the trial
- recompute ok in 3.9 s (cold), every method returns valid models, explanations read well
  ("Sleep 7h 29m vs target 8h → 94% of this input").
- Character: L29, "Hero of Habits", 8/14 achievements, 4 streaks.

## Findings
### Major
1. **Stats sag every morning (incomplete "today").** On the trial day, all 5 stats had a negative `delta_7d` (FOCUS −20.6):
   today's daily score counts inputs that have no data *yet* (`screen_time` arrives at 22:00, `deep_work` at 17:00) as
   `missing: zero`, which drags the window mean down until the evening. For the current, still-incomplete day only,
   treat inputs without data as `skip`, and leave today out of the window entirely when none of the stat's inputs has
   data yet. Past days keep the configured `missing` behaviour. (Contract: decision 0005 → CONTRACTS §7.1 item 12.)
2. **No positive buff can be active in the morning.** Every positive buff in the default rules depends on same-day data
   that arrives later (workout, mood, deep work), except `well_rested`, which competes with the sleep debuff. Add at least one
   positive buff driven by yesterday (`offset_days: 1`), e.g. `momentum`: yesterday's workout ≥ 30 min → STR ×1.05 /
   VIT ×1.05, so the demo (and real users) can see a buff and a debuff at the same time. ws-connectors-a will make the mock
   guarantee a short night last night plus a workout yesterday.

### Minor
3. Progression pace: L29 after 90 days of demo data feels fast for a "99 max" ladder. Consider `growth` 1.18–1.2 or a
   lower per-rule XP. Your call, not required.
4. Note for the mock connector (not engine): `sleep_deprived` fires on 30/90 days, a connectors-a issue (already requested there).

VERDICT: REQUEST_CHANGES
1. Incomplete-day semantics per decision 0005 (missing inputs on the current day = skip; exclude today from the window when no input has data) + tests.
2. Add ≥ 1 positive buff with `offset_days: 1` to the default rules (e.g. `momentum`) + a test that it activates.
