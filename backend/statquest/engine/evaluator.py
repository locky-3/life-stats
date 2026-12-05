"""Pure rules evaluation over daily metrics (CONTRACTS.md §7).

Everything here is a pure function of (rules, daily metrics, today), so it is easy to unit test.

Per-day evaluation order (ascending days):
  daily metrics -> XP rules -> quests (completion grants XP) -> buffs
  -> stats (base from window, x product of active buff multipliers, clamped 0..100)
  -> streaks -> achievements (grant XP once, on the unlock day) -> character level/title.

"Today" is usually incomplete; it is evaluated like any other day.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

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

MAX_LEVEL = 999
MAX_FUTURE_DAYS = 31
"""Metrics dated further than this after `today` (bad device clocks) are ignored."""
DEFAULT_TITLE = "Novice"
_EPS = 1e-9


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


def xp_to_next_level(level: int, base_xp: float, growth: float) -> int:
    """XP needed to go from `level` to `level + 1` = round(base_xp * growth^(level-1))."""
    try:
        need = round(base_xp * growth ** (level - 1))
    except OverflowError:
        return 10**15
    return max(1, min(int(need), 10**15))


def level_for_xp(total_xp: int, base_xp: float, growth: float) -> tuple[int, int, int]:
    """(level, xp_into_level, xp_for_next_level) for a total XP amount. Level 1 = 0 XP."""
    level, remaining = 1, max(0, total_xp)
    while level < MAX_LEVEL:
        need = xp_to_next_level(level, base_xp, growth)
        if remaining < need:
            return level, remaining, need
        remaining -= need
        level += 1
    return MAX_LEVEL, remaining, xp_to_next_level(MAX_LEVEL, base_xp, growth)


def compare(lhs: float, op: Op, rhs: float) -> bool:
    eq = abs(lhs - rhs) <= _EPS * max(1.0, abs(lhs), abs(rhs))
    if op == "==":
        return eq
    if op == "!=":
        return not eq
    if op == "<":
        return lhs < rhs and not eq
    if op == "<=":
        return lhs < rhs or eq
    if op == ">":
        return lhs > rhs and not eq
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


def xp_for_rule(raw: float, per: float, xp: int, daily_cap: int | None) -> int:
    units = math.floor(raw / per + _EPS)
    amount = max(0, units) * xp
    return min(amount, daily_cap) if daily_cap is not None else amount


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


def score_stat_day(stat: StatRule, metrics: Metrics, day: date) -> tuple[float | None, list[InputResult]]:
    """Today's 0..100 score (None = no input had data) and the per-input details."""
    raws = [metric_value(metrics, day, i.metric, i.field) for i in stat.inputs]
    has_data = any(r is not None for r in raws)
    active_weight = sum(
        i.weight for i, r in zip(stat.inputs, raws, strict=True) if not (r is None and i.missing == "skip")
    )
    results: list[InputResult] = []
    total = 0.0
    for inp, raw in zip(stat.inputs, raws, strict=True):
        unit = _row_unit(metrics, day, inp.metric)
        skipped = raw is None and inp.missing == "skip"
        score = input_score(raw, inp)
        contribution = 0.0
        if not skipped and active_weight > 0 and has_data:
            contribution = inp.weight / active_weight * score * 100
            total += contribution
        note = ("no data, ignored" if skipped else "no data, counts as 0") if raw is None else None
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
                score=round(score, 4),
                contribution=round(contribution, 2),
                skipped=skipped,
                note=note,
            )
        )
    return (round(total, 2) if has_data else None), results


def day_range(metric_days: Iterable[date], today: date) -> list[date]:
    """First day with data .. max(today, last day with data), ignoring days far in the future."""
    limit = today + timedelta(days=MAX_FUTURE_DAYS)
    valid = [d for d in metric_days if d <= limit]
    start = min([*valid, today])
    end = max([*valid, today])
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


def evaluate(rules: Rules, metrics: Metrics, today: date) -> Evaluation:
    """Evaluate every day from the first day with data through today."""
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
    days = [_evaluate_day(rules, metrics, d, state, buff_by_id) for d in day_range(metrics.keys(), today)]
    achievements = {
        a.id: AchievementResult(a.id, st.unlocked_on, round(st.progress, 4))
        for a in rules.achievements
        for st in [state.achievements[a.id]]
    }
    return Evaluation(days=days, achievements=achievements)


def _evaluate_day(
    rules: Rules, metrics: Metrics, d: date, st: _State, buff_by_id: Mapping[str, BuffRule]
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
        stats[s.id] = _evaluate_stat(rules, s, metrics, d, st, buffs, buff_by_id)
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
            ast.progress = _achievement_progress(rules, a, st)
            if ast.progress >= 1.0 - _EPS:
                ast.unlocked_on = d
                ast.progress = 1.0
                changed = True
                if a.xp > 0:
                    grant(XpEntry("achievement", a.id, a.xp))

    # 7. character level / title
    level, into, nxt = level_for_xp(st.total_xp, rules.leveling.base_xp, rules.leveling.growth)
    title = _title(rules, level, {sid: r.value for sid, r in stats.items()})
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
) -> StatDayResult:
    score, inputs = score_stat_day(s, metrics, d)
    st.daily_scores[s.id][d] = score
    if score is not None:
        st.missing_inputs[s.id][d] = tuple(
            i.metric for i in inputs if i.raw_value is None and i.missing == "zero"
        )
    window = [d - timedelta(days=k) for k in range(s.window_days)]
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
    value = min(100.0, max(0.0, raw_value))
    value = round(value, 2)
    prev = st.stat_values[s.id].get(d - timedelta(days=7), 0.0)
    level, into, nxt = level_for_xp(st.stat_xp[s.id], rules.leveling.stat_base_xp, rules.leveling.stat_growth)
    result = StatDayResult(
        stat_id=s.id,
        value=value,
        base_value=round(min(100.0, max(0.0, base)), 2),
        daily_score=score,
        inputs=inputs,
        modifiers=modifiers,
        window_days=s.window_days,
        window_days_with_data=len(with_data),
        window_missing_zero=missing_zero,
        clamped=raw_value > 100.0 + _EPS,
        level=level,
        xp=st.stat_xp[s.id],
        xp_into_level=into,
        xp_for_next_level=nxt,
        delta_7d=round(value - prev, 2),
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


def _achievement_progress(rules: Rules, a: AchievementRule, st: _State) -> float:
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
    return max(0.0, min(current / goal, 1.0))


def _title(rules: Rules, level: int, stat_values: Mapping[str, float]) -> str:
    top = max(stat_values.values(), default=0.0)
    for t in rules.character.titles:
        if level < t.min_level:
            continue
        if t.top_stat is not None:
            v = stat_values.get(t.top_stat, 0.0)
            if top <= 0 or v < top - _EPS:
                continue
        return t.title
    return DEFAULT_TITLE
