/** A trimmed-down copy of the default rules, served by the mock API. */
export const MOCK_RULES_TEXT = `# Statquest rules (schema version 1)
# Edit, validate, then save: the engine recomputes your whole history.
version: 1

character:
  name: Wren
  titles:
    - {min_level: 20, top_stat: INT, title: "Archmage of Code"}
    - {min_level: 10, top_stat: INT, title: "Apprentice Coder"}
    - {min_level: 10, top_stat: STR, title: "Iron Wanderer"}
    - {min_level: 1, title: "Novice"}

leveling:
  base_xp: 100
  growth: 1.15
  stat_base_xp: 50
  stat_growth: 1.12

stats:
  - id: STR
    name: Strength
    description: Training and steps
    icon: "💪"
    color: "#ef4444"
    window_days: 7
    inputs:
      - {metric: steps, field: sum, target: 10000, weight: 0.6}
      - {metric: workout, field: sum, target: 45, weight: 0.4}
  - id: VIT
    name: Vitality
    description: Sleep and recovery
    icon: "❤️"
    color: "#22c55e"
    window_days: 7
    inputs:
      - {metric: sleep, field: sum, target: 480, weight: 0.6}
      - {metric: resting_hr, field: avg, target: 58, weight: 0.2, direction: lower_is_better}
      - {metric: hrv, field: avg, target: 60, weight: 0.2}

xp:
  - {id: steps_xp, metric: steps, field: sum, per: 1000, xp: 5, stat: STR, daily_cap: 100}
  - {id: commit_xp, metric: commit, per: 1, xp: 10, stat: INT, daily_cap: 80}

buffs:
  - id: sleep_deprived
    name: Sleep Deprived
    kind: debuff
    icon: "😵"
    description: Under 6h of sleep last night
    when: {metric: sleep, op: "<", value: 360}
    effects: [{stat: INT, multiplier: 0.8}, {stat: FOCUS, multiplier: 0.9}]
    reason: "Slept {value_hm} (< 6h)"

quests:
  - id: walk_8k
    title: Walk 8,000 steps
    description: Get moving
    stat: STR
    metric: steps
    op: ">="
    target: 8000
    xp: 50

streaks:
  - id: well_rested
    name: Well Rested
    when: {metric: sleep, op: ">=", value: 420}

achievements:
  - id: first_commit
    title: Hello, World
    description: Make your first tracked commit
    icon: "🎉"
    xp: 100
    criterion: {total: {metric: commit, field: sum, gte: 1}}
`;
