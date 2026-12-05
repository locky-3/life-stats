"""Pure rules evaluation over daily metrics (CONTRACTS.md §7).

Everything here is a pure function of (rules, daily metrics, today), so it is easy to unit test.

Per-day evaluation order (ascending days):
  daily metrics -> XP rules -> quests (completion grants XP) -> buffs
  -> stats (base from window, x product of active buff multipliers, clamped 0..100)
  -> streaks -> achievements (grant XP once, on the unlock day) -> character level/title.

"Today" (the current local day) is incomplete (CONTRACTS §7.1 item 12, decision 0005): stat inputs
without data yet are skipped instead of counting as 0, and a stat with no data today keeps the window
over the previous days.

Precision: every value keeps full float precision through the evaluation (thresholds, achievements,
titles, deltas); rounding happens only when results are persisted/presented (see `service.py`).
Comparisons `==`, `<=`, `>=` tolerate float noise with a relative tolerance of 1e-9; `!=` is `not ==`;
`<` and `>` are strict (§7.1 item 10).

Numeric range (§7.1 item 9, decision 0011 amended): XP rule units are `floor(value / per + 1e-9)`,
a fixed absolute epsilon on the quotient (computed on the decimal values: the shortest decimal that
round-trips each float, i.e. what the rules file and the metrics say), so float sums such as 0.7 + 0.1
per 0.1 keep their unit while 99,999,999.99995 per 1 is still 99,999,999; XP per rule per day is
clamped at 10^12; levels stop at 1000 (shown as 0/0 progress); a level's cost
is `round(base_xp * growth^(n-1))` computed exactly up to 10^15 and clamped above.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache

from statquest.engine.explain import explain_stat
from statquest.engine.fmt import fmt_hm, fmt_num, fmt_value, metric_label, unit_for
from statquest.engine.rules import (
    WEEKDAYS,
    AchievementRule,
    AggField,
    AllOf,
    AnyOf,
    BuffRule,
    Comparison,
    Condition,
    NotOf,
    Op,
    Rules,
    StatInputRule,
    StatRule,
    iter_comparisons,
)

MAX_LEVEL = 1000
"""Highest character/stat level (the rules accept `min_level`/`level.gte` up to 1000). At the cap,
`xp_into_level` and `xp_for_next_level` are both 0."""
MAX_XP_PER_RULE_DAY = 10**12
FLOOR_EPSILON = Fraction(1, 10**9)  # absolute, added to value / per before flooring (decision 0011)
"""XP one rule can grant on one day (decision 0011); larger results are clamped."""
MAX_LEVEL_COST = 10**15
"""A level's cost is exact up to this and clamped above it (decision 0011)."""
MAX_FUTURE_DAYS = 31
"""Metrics dated further than this after `today` (bad device clocks) are ignored."""
DEFAULT_TITLE = "Novice"
REL_TOL = 1e-9
"""Relative tolerance of `==`, `<=`, `>=` (§7.1 item 10)."""
FAST_FORWARD_AFTER_DAYS = 400
"""Evaluating beyond the last data: once more than every window (≤ 365 days) and condition offset
(≤ 366 days) has passed without data, each day repeats the previous one except for the streak and
`days` counters, so the evaluator jumps straight to the next day an achievement can unlock."""


# --- inputs -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MetricDay:
    """One row of `daily_metrics`."""

    sum: float
    avg: float
    min: float
    max: float
    count: int
    unit: str = ""

    def get(self, agg: AggField) -> float:
        if agg == "count":
            return float(self.count)
        value: float = getattr(self, agg)
        return value


Metrics = Mapping[date, Mapping[str, MetricDay]]


def metric_value(metrics: Metrics, day: date, kind: str, agg: AggField) -> float | None:
    row = metrics.get(day, {}).get(kind)
    return None if row is None else row.get(agg)


# --- results ---------------------------------------------------------------------------


@dataclass(slots=True)
class InputResult:
    metric: str
    field: AggField
    raw_value: float | None
    unit: str
    target: float
    weight: float
    direction: str
    missing: str
    score: float
    contribution: float
    skipped: bool
    note: str | None = None


@dataclass(slots=True)
class ModifierResult:
    buff_id: str
    name: str
    kind: str
    multiplier: float
    reason: str


@dataclass(slots=True)
class StatDayResult:
    stat_id: str
    value: float
    base_value: float
    daily_score: float | None
    inputs: list[InputResult]
    modifiers: list[ModifierResult]
    window_days: int
    window_days_with_data: int
    window_missing_zero: dict[str, int]
    """metric -> days in the window where it had no data but counted as 0 (`missing: zero`)."""
    window_excludes_today: bool
    """The current day has no data for this stat yet, so the window is the previous days (§7.1 item 12)."""
    clamped: bool
    level: int
    xp: int
    xp_into_level: int
    xp_for_next_level: int
    delta_7d: float
    explanation: list[str] = field(default_factory=list)


@dataclass(slots=True)
class BuffResult:
    buff_id: str
    reason: str
    effects: list[tuple[str, float]]


@dataclass(slots=True)
class QuestResult:
    quest_id: str
    progress: float
    has_data: bool
    completed: bool
    xp_reward: int
    unit: str = ""


@dataclass(slots=True)
class StreakResult:
    streak_id: str
    current: int
    best: int
    active_today: bool


@dataclass(frozen=True, slots=True)
class XpEntry:
    source_type: str  # "xp_rule" | "quest" | "achievement"
    source_id: str
    xp: int
    stat_id: str | None = None


@dataclass(slots=True)
class DayResult:
    day: date
    xp_gained: int
    total_xp: int
    level: int
    xp_into_level: int
    xp_for_next_level: int
    title: str
    stats: dict[str, StatDayResult]
    buffs: list[BuffResult]
    quests: list[QuestResult]
    streaks: dict[str, StreakResult]
    ledger: list[XpEntry]


@dataclass(slots=True)
class AchievementResult:
    achievement_id: str
    unlocked_on: date | None
    progress: float


@dataclass(slots=True)
class Evaluation:
    days: list[DayResult]
    achievements: dict[str, AchievementResult]


# --- mechanics (pure helpers) ---------------------------------------------------------


def _exact(value: float | int) -> Fraction:
    """The decimal value a float stands for (its shortest round-tripping repr), as an exact fraction."""
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(Decimal(repr(value)))


def _round_cost(cost: Fraction) -> int:
    """Round half up, at least 1, clamped at MAX_LEVEL_COST."""
    if cost >= MAX_LEVEL_COST:
        return MAX_LEVEL_COST
    return max(1, math.floor(cost + Fraction(1, 2)))


def _cost_exceeds_cap(base_xp: float, growth: float, level: int) -> bool:
    """Cheap float pre-check: is `base_xp * growth^(level-1)` clearly above MAX_LEVEL_COST?"""
    try:
        estimate = float(base_xp) * float(growth) ** (level - 1)
    except OverflowError:
        return True
    return not math.isfinite(estimate) or estimate > 2 * MAX_LEVEL_COST


def xp_to_next_level(level: int, base_xp: float, growth: float) -> int:
    """XP needed to go from `level` to `level + 1` = round(base_xp * growth^(level-1)).

    Exact (computed with fractions on the decimal values, so 100 * 1.15^2 = 132.25 -> 132), rounds
    half up (2.5 -> 3, not banker's rounding), at least 1, and clamped at MAX_LEVEL_COST (10^15).
    """
    level = max(1, level)
    if level <= MAX_LEVEL:
        return _level_costs(float(base_xp), float(growth))[level - 1]
    if _cost_exceeds_cap(base_xp, growth, level):
        return MAX_LEVEL_COST
    return _round_cost(_exact(base_xp) * _exact(growth) ** (level - 1))


@lru_cache(maxsize=32)
def _level_costs(base_xp: float, growth: float) -> tuple[int, ...]:
    """Costs of levels 1..MAX_LEVEL (exact, see `xp_to_next_level`)."""
    costs: list[int] = []
    base, g = _exact(base_xp), _exact(growth)
    cost = base  # base * growth^(level-1), exact
    for level in range(1, MAX_LEVEL + 1):
        if level > 1:
            cost *= g
        if _cost_exceeds_cap(base_xp, growth, level):
            # growth >= 1 (validated): every later level is clamped too; stop growing huge fractions
            costs.extend([MAX_LEVEL_COST] * (MAX_LEVEL + 1 - level))
            break
        costs.append(_round_cost(cost))
    return tuple(costs)


@lru_cache(maxsize=32)
def _level_thresholds(base_xp: float, growth: float) -> tuple[int, ...]:
    """thresholds[i] = total XP needed to reach level i + 1 (thresholds[0] = 0)."""
    out = [0]
    for cost in _level_costs(base_xp, growth)[: MAX_LEVEL - 1]:
        out.append(out[-1] + cost)
    return tuple(out)


def level_for_xp(total_xp: int, base_xp: float, growth: float) -> tuple[int, int, int]:
    """(level, xp_into_level, xp_for_next_level) for a total XP amount. Level 1 = 0 XP.

    Exactly the XP needed for the next level means that level with 0 XP into it. MAX_LEVEL (1000)
    is the last level: there it is (1000, 0, 0), however much XP keeps accumulating in `total_xp`.
    """
    thresholds = _level_thresholds(float(base_xp), float(growth))
    total = max(0, total_xp)
    level = bisect_right(thresholds, total)
    if level >= MAX_LEVEL:
        return MAX_LEVEL, 0, 0
    return level, total - thresholds[level - 1], _level_costs(float(base_xp), float(growth))[level - 1]


def approx_equal(lhs: float, rhs: float) -> bool:
    """Equal within a relative tolerance of 1e-9 (so `1e-10 == 0` is false)."""
    return lhs == rhs or abs(lhs - rhs) <= REL_TOL * max(abs(lhs), abs(rhs))


def compare(lhs: float, op: Op, rhs: float) -> bool:
    """§7.1 item 10: `==`, `<=`, `>=` tolerate float noise; `<` and `>` are strict.

    `!=` is the negation of `==`, so exactly one of the two always holds.
    """
    if op == "<":
        return lhs < rhs
    if op == ">":
        return lhs > rhs
    eq = approx_equal(lhs, rhs)
    if op == "==":
        return eq
    if op == "!=":
        return not eq
    if op == "<=":
        return lhs < rhs or eq
    return lhs > rhs or eq


def eval_condition(cond: Condition, metrics: Metrics, day: date) -> bool:
    if isinstance(cond, Comparison):
        raw = metric_value(metrics, day - timedelta(days=cond.offset_days), cond.metric, cond.field)
        return cond.missing if raw is None else compare(raw, cond.op, cond.value)
    if isinstance(cond, AllOf):
        return all(eval_condition(c, metrics, day) for c in cond.all)
    if isinstance(cond, AnyOf):
        return any(eval_condition(c, metrics, day) for c in cond.any)
    assert isinstance(cond, NotOf)
    return not eval_condition(cond.not_, metrics, day)


def input_score(raw: float | None, inp: StatInputRule) -> float:
    """0..1. higher_is_better: min(raw/target, 1); lower_is_better: 1 if raw<=target else target/raw."""
    if raw is None:
        return 0.0
    if inp.direction == "higher_is_better":
        return max(0.0, min(raw / inp.target, 1.0))
    if raw <= inp.target:
        return 1.0
    return max(0.0, min(inp.target / raw, 1.0))


def full_units(raw: float, per: float) -> int:
    """`floor(raw / per + 1e-9)` for raw >= 0 and per > 0 (§7.1 item 9, decision 0011 amended).

    The quotient is computed exactly on the decimal values, then a fixed absolute epsilon of 1e-9 is
    added before flooring: 0.3 per 0.1 is 3, 0.7 + 0.1 (= 0.7999999999999999) per 0.1 is 8, and
    99,999,999.99995 per 1 is 99,999,999 (a 5e-5 shortfall is far above the epsilon).
    """
    return math.floor(_exact(raw) / _exact(per) + FLOOR_EPSILON)


def xp_for_rule(raw: float, per: float, xp: int, daily_cap: int | None) -> int:
    """`floor(value / per + 1e-9) * xp` (negative values give 0), then `daily_cap` (§7.1 item 9), and never
    more than MAX_XP_PER_RULE_DAY (10^12, decision 0011)."""
    if not raw > 0 or not per > 0 or xp <= 0:  # also rejects NaN
        return 0
    limit = MAX_XP_PER_RULE_DAY if daily_cap is None else min(daily_cap, MAX_XP_PER_RULE_DAY)
    if not math.isfinite(raw):
        return limit
    return min(full_units(raw, per) * xp, limit)


def render_reason(buff: BuffRule, metrics: Metrics, day: date) -> str:
    """Fill {value} {value_hm} {target} {target_hm} {metric} from the condition's first comparison."""
    primary = next(iter_comparisons(buff.when))
    raw = metric_value(metrics, day - timedelta(days=primary.offset_days), primary.metric, primary.field)
    unit = _row_unit(metrics, day, primary.metric)
    if buff.reason is None:
        shown = "no data" if raw is None else fmt_value(raw, unit, primary.field)
        target = fmt_value(primary.value, unit, primary.field)
        return f"{metric_label(primary.metric)} {shown} {primary.op} {target}"
    values = {
        "value": "no data" if raw is None else fmt_num(raw),
        "value_hm": "no data" if raw is None else fmt_hm(raw),
        "target": fmt_num(primary.value),
        "target_hm": fmt_hm(primary.value),
        "metric": metric_label(primary.metric),
    }
    out = buff.reason
    for key, val in values.items():
        out = out.replace("{" + key + "}", val)
    return out


def score_stat_day(
    stat: StatRule, metrics: Metrics, day: date, *, incomplete: bool = False
) -> tuple[float | None, list[InputResult]]:
    """The day's 0..100 score (None = no input had data) and the per-input details.

    `incomplete=True` (the current day, §7.1 item 12): inputs without data yet are skipped, whatever
    their `missing` setting, so a stat doesn't sag in the morning before the data arrives.
    """
    raws = [metric_value(metrics, day, i.metric, i.field) for i in stat.inputs]
    has_data = any(r is not None for r in raws)

    def skips(inp: StatInputRule, raw: float | None) -> bool:
        return raw is None and (incomplete or inp.missing == "skip")

    active_weight = sum(i.weight for i, r in zip(stat.inputs, raws, strict=True) if not skips(i, r))
    results: list[InputResult] = []
    total = 0.0
    for inp, raw in zip(stat.inputs, raws, strict=True):
        unit = _row_unit(metrics, day, inp.metric)
        skipped = skips(inp, raw)
        score = input_score(raw, inp)
        contribution = 0.0
        if not skipped and active_weight > 0 and has_data:
            contribution = inp.weight / active_weight * score * 100
            total += contribution
        note: str | None = None
        if raw is None:
            if skipped and inp.missing == "zero":
                note = "no data yet today, ignored"
            else:
                note = "no data, ignored" if skipped else "no data, counts as 0"
        results.append(
            InputResult(
                metric=inp.metric,
                field=inp.field,
                raw_value=raw,
                unit=unit,
                target=inp.target,
                weight=inp.weight,
                direction=inp.direction,
                missing=inp.missing,
                score=score,
                contribution=contribution,
                skipped=skipped,
                note=note,
            )
        )
    return (total if has_data else None), results


def day_range(metric_days: Iterable[date], today: date, through: date | None = None) -> list[date]:
    """First day with data .. max(today, last day with data[, through]), ignoring days far in the future."""
    limit = today + timedelta(days=MAX_FUTURE_DAYS)
    valid = [d for d in metric_days if d <= limit]
    start = min([*valid, today])
    end = max([*valid, today, *([through] if through else [])])
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _row_unit(metrics: Metrics, day: date, kind: str) -> str:
    row = metrics.get(day, {}).get(kind)
    return unit_for(kind, row.unit if row else "")


# --- the evaluation loop ------------------------------------------------------------------


@dataclass(slots=True)
class _AchievementState:
    unlocked_on: date | None = None
    progress: float = 0.0


@dataclass(slots=True)
class _State:
    total_xp: int = 0
    stat_xp: dict[str, int] = field(default_factory=dict)
    daily_scores: dict[str, dict[date, float | None]] = field(default_factory=dict)
    missing_inputs: dict[str, dict[date, tuple[str, ...]]] = field(default_factory=dict)
    stat_values: dict[str, dict[date, float]] = field(default_factory=dict)
    stat_max: dict[str, float] = field(default_factory=dict)
    streak_run: dict[str, int] = field(default_factory=dict)
    streak_best: dict[str, int] = field(default_factory=dict)
    totals: dict[tuple[str, str], float] = field(default_factory=dict)
    days_held: dict[str, int] = field(default_factory=dict)
    achievements: dict[str, _AchievementState] = field(default_factory=dict)


def evaluate(
    rules: Rules,
    metrics: Metrics,
    today: date,
    through: date | None = None,
    *,
    fast_forward: bool = True,
) -> Evaluation:
    """Evaluate every day from the first day with data through today (or `through`, if later).

    `today` is the current local day: it is the incomplete day (§7.1 item 12) and anchors the
    future-data limit (data dated more than 31 days after it is ignored, §7.1 item 8). `through`
    only extends the range (used to read days after the last data).

    Every day of the natural range (first day with data .. max(today, last data day)) is returned.
    Beyond it, once nothing but streak/`days` counters can change (FAST_FORWARD_AFTER_DAYS without
    data), days on which no achievement can unlock are skipped exactly instead of evaluated one by
    one (`fast_forward=False` evaluates them all; the result for `through` is the same). The last
    day (`through`) is always in `days`.
    """
    limit = today + timedelta(days=MAX_FUTURE_DAYS)
    metrics = {d: row for d, row in metrics.items() if d <= limit}
    state = _State(
        stat_xp={s.id: 0 for s in rules.stats},
        daily_scores={s.id: {} for s in rules.stats},
        missing_inputs={s.id: {} for s in rules.stats},
        stat_values={s.id: {} for s in rules.stats},
        stat_max={s.id: 0.0 for s in rules.stats},
        streak_run={s.id: 0 for s in rules.streaks},
        streak_best={s.id: 0 for s in rules.streaks},
        achievements={a.id: _AchievementState() for a in rules.achievements},
    )
    buff_by_id = {b.id: b for b in rules.buffs}
    start = min([*metrics, today])
    natural_end = max([*metrics, today])
    end = max(natural_end, through) if through else natural_end
    steady_from = natural_end + timedelta(days=FAST_FORWARD_AFTER_DAYS)
    days: list[DayResult] = []
    d = start
    while True:
        if fast_forward and d > steady_from:
            target = min(_next_unlock_day(rules, metrics, d, state), end)
            if target > d:
                _skip_steady_days(rules, metrics, d, (target - d).days, state)
                d = target
        days.append(_evaluate_day(rules, metrics, d, state, buff_by_id, today))
        if d >= end:
            break
        d += timedelta(days=1)
    achievements = {
        a.id: AchievementResult(a.id, st.unlocked_on, st.progress)
        for a in rules.achievements
        for st in [state.achievements[a.id]]
    }
    return Evaluation(days=days, achievements=achievements)


def _next_unlock_day(rules: Rules, metrics: Metrics, d: date, st: _State) -> date:
    """Steady state (no data in any window/offset): the earliest day >= d on which a locked
    achievement can unlock. Only `streak` and `days` counters still change (by one per day when
    their condition holds, which is now the same every day); XP, levels, stats and totals only
    change through those unlocks, so `level` criteria can only follow on the same day (cascade)."""
    best = date.max
    for a in rules.achievements:
        if st.achievements[a.id].unlocked_on is not None:
            continue
        c = a.criterion
        if c.streak is not None:
            sk = next((x for x in rules.streaks if x.id == c.streak.id), None)
            if sk is None or not eval_condition(sk.when, metrics, d):
                continue
            # after day d + k the run is run + k + 1 (best follows it once it is the longest)
            k = max(0, c.streak.gte - st.streak_run[sk.id] - 1)
        elif c.days is not None:
            if not eval_condition(c.days.when, metrics, d):
                continue
            k = max(0, c.days.gte - st.days_held.get(a.id, 0) - 1)
        else:
            continue
        try:
            best = min(best, d + timedelta(days=k))
        except OverflowError:
            continue
    return best


def _skip_steady_days(rules: Rules, metrics: Metrics, d: date, n: int, st: _State) -> None:
    """Apply `n` steady days starting at `d` (none of which unlocks anything) to the counters."""
    for sk in rules.streaks:
        if eval_condition(sk.when, metrics, d):
            st.streak_run[sk.id] += n
            st.streak_best[sk.id] = max(st.streak_best[sk.id], st.streak_run[sk.id])
        else:
            st.streak_run[sk.id] = 0
    for a in rules.achievements:
        if a.criterion.days is not None and eval_condition(a.criterion.days.when, metrics, d):
            st.days_held[a.id] = st.days_held.get(a.id, 0) + n
    # Stats need nothing: with no data in any window every skipped day's value is 0 (base 0), which
    # is also what `_evaluate_stat` assumes for a day it has no value for (delta_7d).


def _evaluate_day(
    rules: Rules, metrics: Metrics, d: date, st: _State, buff_by_id: Mapping[str, BuffRule], today: date
) -> DayResult:
    ledger: list[XpEntry] = []

    def grant(entry: XpEntry) -> None:
        ledger.append(entry)
        st.total_xp += entry.xp
        if entry.stat_id is not None:
            st.stat_xp[entry.stat_id] += entry.xp

    # 1. XP rules
    for rule in rules.xp:
        raw = metric_value(metrics, d, rule.metric, rule.field)
        if raw is None:
            continue
        amount = xp_for_rule(raw, rule.per, rule.xp, rule.daily_cap)
        if amount > 0:
            grant(XpEntry("xp_rule", rule.id, amount, rule.stat))

    # 2. quests
    weekday = WEEKDAYS[d.weekday()]
    quests: list[QuestResult] = []
    for q in rules.quests:
        if weekday not in q.weekdays:
            continue
        raw = metric_value(metrics, d, q.metric, q.field)
        completed = raw is not None and compare(raw, q.op, q.target)
        quests.append(
            QuestResult(
                q.id,
                raw if raw is not None else 0.0,
                raw is not None,
                completed,
                q.xp,
                _row_unit(metrics, d, q.metric),
            )
        )
        if completed and q.xp > 0:
            grant(XpEntry("quest", q.id, q.xp, q.stat))

    # 3. buffs
    buffs: list[BuffResult] = []
    for b in rules.buffs:
        if eval_condition(b.when, metrics, d):
            buffs.append(
                BuffResult(b.id, render_reason(b, metrics, d), [(e.stat, e.multiplier) for e in b.effects])
            )

    # 4. stats
    stats: dict[str, StatDayResult] = {}
    for s in rules.stats:
        stats[s.id] = _evaluate_stat(rules, s, metrics, d, st, buffs, buff_by_id, incomplete=d == today)
    for sid, res in stats.items():
        st.stat_values[sid][d] = res.value
        st.stat_max[sid] = max(st.stat_max[sid], res.value)

    # 5. streaks
    streaks: dict[str, StreakResult] = {}
    for sk in rules.streaks:
        prev = st.streak_run[sk.id]
        held = eval_condition(sk.when, metrics, d)
        run = prev + 1 if held else 0
        st.streak_run[sk.id] = run
        st.streak_best[sk.id] = max(st.streak_best[sk.id], run)
        streaks[sk.id] = StreakResult(sk.id, current=prev, best=st.streak_best[sk.id], active_today=held)

    # 6. achievements (grant XP once on the unlock day; re-check until stable so that
    #    XP from one unlock can satisfy a level criterion the same day)
    _accumulate_achievement_inputs(rules.achievements, metrics, d, st)
    changed = True
    while changed:
        changed = False
        for a in rules.achievements:
            ast = st.achievements[a.id]
            if ast.unlocked_on is not None:
                continue
            ast.progress, reached = _achievement_progress(rules, a, st)
            if reached:
                ast.unlocked_on = d
                ast.progress = 1.0
                changed = True
                if a.xp > 0:
                    grant(XpEntry("achievement", a.id, a.xp))

    # 7. character level / title
    level, into, nxt = level_for_xp(st.total_xp, rules.leveling.base_xp, rules.leveling.growth)
    title = title_for(rules, level, {sid: r.value for sid, r in stats.items()})
    return DayResult(
        day=d,
        xp_gained=sum(e.xp for e in ledger),
        total_xp=st.total_xp,
        level=level,
        xp_into_level=into,
        xp_for_next_level=nxt,
        title=title,
        stats=stats,
        buffs=buffs,
        quests=quests,
        streaks=streaks,
        ledger=ledger,
    )


def _evaluate_stat(
    rules: Rules,
    s: StatRule,
    metrics: Metrics,
    d: date,
    st: _State,
    buffs: list[BuffResult],
    buff_by_id: Mapping[str, BuffRule],
    *,
    incomplete: bool = False,
) -> StatDayResult:
    score, inputs = score_stat_day(s, metrics, d, incomplete=incomplete)
    st.daily_scores[s.id][d] = score
    if score is not None:
        st.missing_inputs[s.id][d] = tuple(i.metric for i in inputs if i.raw_value is None and not i.skipped)
    # §7.1 item 12: on the current day with no data for this stat yet, today is left out of the
    # window and the window covers the previous `window_days` days (a 1-day window = yesterday).
    excludes_today = incomplete and score is None
    first = 1 if excludes_today else 0
    window = [d - timedelta(days=k) for k in range(first, first + s.window_days)]
    scored = [st.daily_scores[s.id].get(x) for x in window]
    with_data = [v for v in scored if v is not None]
    base = sum(with_data) / len(with_data) if with_data else 0.0
    missing_zero: dict[str, int] = {}
    for x in window:
        for m in st.missing_inputs[s.id].get(x, ()):
            missing_zero[m] = missing_zero.get(m, 0) + 1

    modifiers: list[ModifierResult] = []
    product = 1.0
    for b in buffs:
        for stat_id, mult in b.effects:
            if stat_id == s.id:
                rule = buff_by_id[b.buff_id]
                modifiers.append(ModifierResult(b.buff_id, rule.name, rule.kind, mult, b.reason))
                product *= mult
    raw_value = base * product
    value = min(100.0, max(0.0, raw_value))  # full precision; rounded only for presentation
    prev = st.stat_values[s.id].get(d - timedelta(days=7), 0.0)
    level, into, nxt = level_for_xp(st.stat_xp[s.id], rules.leveling.stat_base_xp, rules.leveling.stat_growth)
    result = StatDayResult(
        stat_id=s.id,
        value=value,
        base_value=min(100.0, max(0.0, base)),
        daily_score=score,
        inputs=inputs,
        modifiers=modifiers,
        window_days=s.window_days,
        window_days_with_data=len(with_data),
        window_missing_zero=missing_zero,
        window_excludes_today=excludes_today,
        clamped=raw_value > 100.0 and not approx_equal(raw_value, 100.0),
        level=level,
        xp=st.stat_xp[s.id],
        xp_into_level=into,
        xp_for_next_level=nxt,
        delta_7d=value - prev,
    )
    result.explanation = explain_stat(s, result)
    return result


def _accumulate_achievement_inputs(
    achievements: list[AchievementRule], metrics: Metrics, d: date, st: _State
) -> None:
    seen_totals: set[tuple[str, str]] = set()
    for a in achievements:
        c = a.criterion
        if c.total is not None:
            key = (c.total.metric, c.total.field)
            if key not in seen_totals:
                seen_totals.add(key)
                raw = metric_value(metrics, d, *key)
                st.totals[key] = st.totals.get(key, 0.0) + (raw or 0.0)
        if c.days is not None and eval_condition(c.days.when, metrics, d):
            st.days_held[a.id] = st.days_held.get(a.id, 0) + 1


def _achievement_progress(rules: Rules, a: AchievementRule, st: _State) -> tuple[float, bool]:
    """(progress 0..1, criterion reached). Reached = `current >= goal` with the §7.1 tolerance."""
    c = a.criterion
    if c.total is not None:
        current, goal = st.totals.get((c.total.metric, c.total.field), 0.0), c.total.gte
    elif c.streak is not None:
        current, goal = float(st.streak_best.get(c.streak.id, 0)), float(c.streak.gte)
    elif c.level is not None:
        level, _, _ = level_for_xp(st.total_xp, rules.leveling.base_xp, rules.leveling.growth)
        current, goal = float(level), float(c.level.gte)
    elif c.stat is not None:
        current, goal = st.stat_max.get(c.stat.id, 0.0), c.stat.gte
    else:
        assert c.days is not None
        current, goal = float(st.days_held.get(a.id, 0)), float(c.days.gte)
    reached = compare(current, ">=", goal)
    return (1.0 if reached else max(0.0, min(current / goal, 1.0))), reached


def title_for(rules: Rules, level: int, stat_values: Mapping[str, float]) -> str:
    """§7.1 item 6: first match from the top; `top_stat` matches when that stat equals the day's
    highest value (ties match) and that value is > 0; no match -> "Novice"."""
    top = max(stat_values.values(), default=0.0)
    for t in rules.character.titles:
        if level < t.min_level:
            continue
        if t.top_stat is not None:
            v = stat_values.get(t.top_stat, 0.0)
            if not top > 0 or not (v >= top or approx_equal(v, top)):
                continue
        return t.title
    return DEFAULT_TITLE
