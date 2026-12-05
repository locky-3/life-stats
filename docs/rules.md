# Rules cookbook

Everything game-like in Statquest (stats, XP, buffs and debuffs, quests, streaks, achievements, titles) comes
from one YAML file. The shipped defaults are [`config/rules.yaml`](../config/rules.yaml), heavily commented.
The full schema and its evaluation semantics are pinned in
[CONTRACTS.md §7](../CONTRACTS.md#7-rules-yaml-configrulesyaml-schema-version-1); this page is the practical
version.

## Where your rules live

* On first start, the defaults are copied to `STATQUEST_RULES_PATH` (`/data/rules.yaml` in Docker,
  `./data/rules.yaml` in `make dev`). Later changes to `config/rules.yaml` do not overwrite your copy.
* Edit them on the **Rules** page: **Validate** checks without saving, **Save** (or Ctrl/⌘+S) validates, writes
  the file atomically and recomputes your whole history. Invalid rules are never saved.
* You can also edit the file directly; the next recompute (every 15 minutes, after new data, or
  `POST /api/v1/recompute`) picks it up. If the file is invalid then, the previous results stay visible and the
  recompute reports the errors.
* To go back to the defaults, delete your copy and restart, or paste `config/rules.yaml` into the editor.

## How a day is scored

For each day, in order: daily metrics → XP rules → quests → buffs → stats → streaks → achievements →
character level and title.

* A **stat** is the mean of its daily scores over `window_days`, counting only days on which at least one of
  its inputs had data, then multiplied by every active buff's multiplier and clamped to 0..100.
* A **daily score** is the weighted sum of input scores. `higher_is_better`: `min(value / target, 1)`.
  `lower_is_better`: 1 at or below the target, `target / value` above it.
* **Today is incomplete**: an input without data yet is skipped (not scored as 0) for the current day only.
* **Sleep counts toward the day you wake up** (sleep is anchored on its end time).

## Recipes

**Add a stat.** Append to `stats:` with a 2–16 character upper-case id and at least one input:

```yaml
- id: ZEN
  name: Zen
  description: Calm and mood
  icon: "🧘"
  color: "#a78bfa"
  window_days: 14                 # smoother: average over 2 weeks
  inputs:
    - {metric: custom.meditation, target: 20, weight: 2}          # minutes, logged manually
    - {metric: mood, field: avg, target: 4, weight: 1, missing: skip}
```

Then reference `ZEN` from XP rules (`stat: ZEN`), quests, buff effects or titles (`top_stat: ZEN`).

**Track something the catalogue doesn't have.** Log it as `custom.<name>` (lowercase letters, digits and
underscores), with the manual entry form or the webhook, and use that kind anywhere a metric is expected:

```bash
curl -X POST http://127.0.0.1:8080/api/v1/connectors/webhook/push \
  -H "Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN" -H 'Content-Type: application/json' \
  --data '{"kind": "custom.pushups", "value": 40, "unit": "count"}'
```

**Stop a stat from being capped by data you don't collect.** Set that input to `missing: skip` (or delete it).
With `missing: zero` (the default), every past day without that metric scores 0 for it.

**Lower is better.** `direction: lower_is_better` gives 1.0 at or below the target and `target / value` above
it. Good for CO₂, resting heart rate and screen time:

```yaml
- {metric: screen_time, target: 120, weight: 1, direction: lower_is_better}
```

**Earn XP for volume.** Every full `per` units grants `xp`, optionally capped per day and also credited to a
stat:

```yaml
xp:
  - {id: reading_xp, metric: learning, per: 15, xp: 10, stat: INT, daily_cap: 60}
```

**A debuff based on yesterday.** Use `offset_days: 1`:

```yaml
- id: late_night_coding
  name: Night Owl
  kind: debuff
  icon: "🦉"
  description: Coded more than 5 hours yesterday
  when: {metric: coding_time, op: ">", value: 300, offset_days: 1}
  effects: [{stat: VIT, multiplier: 0.9}]
  reason: "Coded {value_hm} yesterday"
```

**Combine conditions.** `all`, `any` and `not` nest freely:

```yaml
when:
  any:
    - {metric: sleep, op: "<", value: 360}
    - all:
        - {metric: co2, field: avg, op: ">", value: 1200}
        - not: {metric: workout, op: ">", value: 0}
```

**Treat "no data" as true.** Add `missing: true` to a comparison, for example so that a day without any
screen-time data counts as a light day.

**Weekday-only quest.**

```yaml
- {id: standup_walk, title: "Walk 3,000 steps", metric: steps, op: ">=", target: 3000, xp: 20,
   weekdays: [mon, tue, wed, thu, fri]}
```

A quest needs data to complete: a `<` quest on a day with no data is not completed.

**Streaks.** A streak counts consecutive days on which a condition held. `current` counts up to yesterday,
`active_today` says whether today already counts, and `best` is the record:

```yaml
streaks:
  - {id: step_streak, name: Step Streak, when: {metric: steps, op: ">=", value: 8000}}
```

**Achievement types.**

```yaml
criterion: {total: {metric: distance, gte: 100000}}            # all-time sum (meters)
criterion: {total: {metric: workout, field: count, gte: 50}}   # 50 workouts logged
criterion: {streak: {id: well_rested, gte: 30}}                # best streak (id from streaks:)
criterion: {level: {gte: 25}}                                  # character level
criterion: {stat: {id: FOCUS, gte: 90}}                        # reached on any day
criterion: {days: {when: {metric: mood, field: avg, op: ">=", value: 4}, gte: 100}}
```

**Make levelling slower or faster.** XP to go from level n to n+1 is `round(base_xp * growth^(n-1))`.
`leveling.base_xp` sets the cost of level 2 and `growth` how fast it ramps up (1.15 = each level costs 15%
more). Save and your whole history is re-levelled.

**Titles.** The first match from the top wins, so order them from rarest to most common and end with
`{min_level: 1, title: …}`. `top_stat: INT` matches when INT is one of your highest stats that day and its value is positive.

**Reason placeholders.** `{value}`, `{value_hm}` (minutes as "5h 10m"), `{target}`, `{target_hm}` and
`{metric}`, all taken from the first comparison in `when`. Without `reason`, one is generated
("Sleep 5h 10m < 6h").

## Comparisons and numeric limits

* `==`, `<=` and `>=` tolerate float noise (relative 1e-9), so `value: 480` matches 479.9999999. `!=` is exactly
  "not `==`" (same tolerance). `<` and `>` are strict.
* XP rules compute `floor(value / per) * xp` exactly (no tolerance), then apply `daily_cap`. Negative values
  give 0.
* Supported range (decision 0011): `per` must be at least `0.000001` (smaller is a validation error); one XP
  rule grants at most 10^12 XP per day (larger results are clamped); the character level is capped at **1000**
  (at the cap the XP bar shows 0 / 0); a per-level cost is computed exactly up to 10^15 XP and clamped above.
  Inside these limits every formula on this page is exact. No realistic rules file gets near them.

## Errors

Every error names its location, for example:

```
stats[0].inputs[0].target: must be > 0
quests[3].weekdays[0]: must be one of 'mon', 'tue', … (got 'monday')
buffs[1].wieght: unknown key (did you mean 'weight'?)
yaml: line 2: duplicate key 'version' (first defined on line 1)
```

Limits keep a hostile or broken file from hurting the app: 200 KB of text, nesting up to 24 levels, at most
50,000 nodes after YAML aliases are expanded, no recursive aliases and no duplicate keys.
