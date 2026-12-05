"""Evaluator unit tests. Every expectation is computed by hand in the comments."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from statquest.engine.evaluator import (
    DEFAULT_TITLE,
    MAX_FUTURE_DAYS,
    MAX_XP_PER_RULE_DAY,
    Metrics,
    compare,
    day_range,
    eval_condition,
    evaluate,
    full_units,
    input_score,
    level_for_xp,
    render_reason,
    score_stat_day,
    title_for,
    xp_for_rule,
    xp_to_next_level,
)
from statquest.engine.rules import Comparison, StatInputRule, parse_rules
from tests.engine.conftest import DEFAULT_RULES_PATH, make_rules, md

D0 = date(2026, 3, 2)  # a Monday


def day(n: int) -> date:
    return D0 + timedelta(days=n)


def stat(stat_id: str, inputs: list[dict[str, Any]], window: int = 1, **kw: Any) -> dict[str, Any]:
    return {"id": stat_id, "name": stat_id.title(), "window_days": window, "inputs": inputs, **kw}


# --- leveling ------------------------------------------------------------------------


def test_xp_to_next_level_formula() -> None:
    # round(100 * 1.15^(n-1)): 100, 115, 132.25 -> 132, 152.0875 -> 152
    assert [xp_to_next_level(n, 100, 1.15) for n in (1, 2, 3, 4)] == [100, 115, 132, 152]
    assert xp_to_next_level(10_000, 100, 10) == 10**15  # overflow guarded


@pytest.mark.parametrize(
    ("total", "expected"),
    [
        (0, (1, 0, 100)),
        (99, (1, 99, 100)),
        (100, (2, 0, 115)),
        (214, (2, 114, 115)),
        (215, (3, 0, 132)),
        (300, (3, 85, 132)),
        (-5, (1, 0, 100)),
    ],
)
def test_level_for_xp(total: int, expected: tuple[int, int, int]) -> None:
    assert level_for_xp(total, 100, 1.15) == expected


def test_level_is_capped() -> None:
    level, into, nxt = level_for_xp(10**12, 1, 1)
    # MAX_LEVEL = 1000, matching the rules' caps; at the cap progress shows 0/0 (decision 0011)
    assert (level, into, nxt) == (1000, 0, 0)


# --- primitives ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lhs", "op", "rhs", "expected"),
    [
        (1, "<", 2, True),
        (2, "<", 2, False),
        (2, "<=", 2, True),
        (3, ">", 2, True),
        (2, ">=", 2, True),
        (0.1 + 0.2, "==", 0.3, True),  # float noise tolerated
        (0.1 + 0.2, "<=", 0.3, True),
        (0.1 + 0.2, ">", 0.3, True),  # `<` and `>` are strict (§7.1 item 10)
        (1, "!=", 2, True),
    ],
)
def test_compare(lhs: float, op: Any, rhs: float, expected: bool) -> None:
    assert compare(lhs, op, rhs) is expected


def test_xp_for_rule() -> None:
    assert xp_for_rule(2999, 1000, 5, None) == 10  # 2 full thousands x 5
    assert xp_for_rule(3000, 1000, 5, None) == 15
    assert xp_for_rule(50_000, 1000, 5, 100) == 100  # capped
    assert xp_for_rule(0.3, 0.1, 1, None) == 3  # float noise does not lose a unit
    assert xp_for_rule(-500, 100, 5, None) == 0


def test_input_score() -> None:
    hi = StatInputRule(metric="steps", target=10000)
    lo = StatInputRule(metric="resting_hr", field="avg", target=60, direction="lower_is_better")
    assert input_score(5000, hi) == 0.5
    assert input_score(20000, hi) == 1.0
    assert input_score(-10, hi) == 0.0
    assert input_score(None, hi) == 0.0
    assert input_score(50, lo) == 1.0
    assert input_score(75, lo) == pytest.approx(0.8)  # 60 / 75


def test_day_range_includes_today_and_ignores_far_future() -> None:
    today = day(5)
    assert day_range([], today) == [today]
    assert day_range([day(2)], today) == [day(2), day(3), day(4), today]
    far = today + timedelta(days=MAX_FUTURE_DAYS + 1)
    assert day_range([day(4), far], today)[-1] == today
    assert day_range([day(7)], today)[-1] == day(7)


# --- conditions ----------------------------------------------------------------------


def test_conditions_all_any_not_offset_missing() -> None:
    rules = make_rules(
        buffs=[
            {
                "id": "lazy",
                "name": "Lazy",
                "kind": "debuff",
                "when": {
                    "all": [
                        {"metric": "steps", "op": "<", "value": 3000, "offset_days": 1},
                        {"not": {"metric": "workout", "op": ">", "value": 0, "offset_days": 1}},
                    ]
                },
                "effects": [{"stat": "STR", "multiplier": 0.9}],
            },
            {
                "id": "moody",
                "name": "Moody",
                "kind": "debuff",
                "when": {
                    "any": [
                        {"metric": "mood", "field": "avg", "op": "<", "value": 2},
                        {"metric": "mood", "field": "avg", "op": "<", "value": 0, "missing": True},
                    ]
                },
                "effects": [{"stat": "STR", "multiplier": 0.9}],
            },
        ]
    )
    lazy, moody = rules.buffs[0].when, rules.buffs[1].when
    metrics: Metrics = {day(0): {"steps": md(2000)}, day(1): {"steps": md(9000), "mood": md(4)}}
    assert eval_condition(lazy, metrics, day(1)) is True  # yesterday 2000 steps, no workout
    assert eval_condition(lazy, metrics, day(0)) is False  # no data the day before -> missing=False
    assert eval_condition(lazy, metrics, day(2)) is False  # yesterday 9000 steps
    assert eval_condition(moody, metrics, day(1)) is False  # mood 4, data present
    assert eval_condition(moody, metrics, day(0)) is True  # no mood data -> missing: true


# --- stats -----------------------------------------------------------------------------


def test_weighted_daily_score_and_missing_modes() -> None:
    rules = make_rules(
        stats=[
            stat(
                "STR",
                [
                    {"metric": "steps", "target": 10000, "weight": 3},
                    {"metric": "workout", "target": 60, "weight": 1},
                ],
            ),
            stat(
                "SKP",
                [
                    {"metric": "steps", "target": 10000, "weight": 3},
                    {"metric": "workout", "target": 60, "weight": 1, "missing": "skip"},
                ],
            ),
        ]
    )
    str_rule, skp_rule = rules.stats
    both: Metrics = {D0: {"steps": md(5000), "workout": md(30)}}
    only_steps: Metrics = {D0: {"steps": md(5000)}}
    # 0.75 * 0.5 + 0.25 * 0.5 = 0.5 -> 50
    score, inputs = score_stat_day(str_rule, both, D0)
    assert score == 50.0
    assert [i.contribution for i in inputs] == [37.5, 12.5]
    # missing: zero -> workout scores 0: 0.75 * 0.5 = 37.5
    score, inputs = score_stat_day(str_rule, only_steps, D0)
    assert score == 37.5
    assert inputs[1].note == "no data, counts as 0"
    # missing: skip -> weights renormalised to steps only: 0.5 -> 50
    score, inputs = score_stat_day(skp_rule, only_steps, D0)
    assert score == 50.0
    assert inputs[1].skipped and inputs[1].note == "no data, ignored"
    # no input has data -> no score for the day
    assert score_stat_day(str_rule, {}, D0)[0] is None


def test_window_mean_uses_days_with_data_only() -> None:
    rules = make_rules(stats=[stat("STR", [{"metric": "steps", "target": 10000}], window=3)])
    metrics: Metrics = {day(0): {"steps": md(6000)}, day(2): {"steps": md(3000)}}
    ev = evaluate(rules, metrics, day(2))
    s = ev.days[-1].stats["STR"]
    # window = day0 (60), day1 (no data), day2 (30) -> mean(60, 30) = 45
    assert s.daily_score == 30.0
    assert s.base_value == 45.0
    assert s.value == 45.0
    assert s.window_days_with_data == 2
    # day 1 has no data: its value is the mean of the window so far (day0 only)
    assert ev.days[1].stats["STR"].value == 60.0
    assert ev.days[1].stats["STR"].daily_score is None


def test_window_counts_missing_zero_inputs() -> None:
    rules = make_rules(
        stats=[
            stat(
                "VIT",
                [{"metric": "sleep", "target": 480}, {"metric": "hrv", "field": "avg", "target": 60}],
                window=7,
            )
        ]
    )
    metrics: Metrics = {day(i): {"hrv": md(60)} for i in range(3)}
    metrics[day(2)] = {"hrv": md(60), "sleep": md(480)}
    s = evaluate(rules, metrics, day(2)).days[-1].stats["VIT"]
    # day0, day1: hrv 1.0 * 0.5 + sleep 0 -> 50; day2: 100 -> mean = 66.67
    assert s.base_value == pytest.approx(200 / 3)
    assert s.window_missing_zero == {"sleep": 2}


def test_buff_multipliers_and_clamp() -> None:
    rules = make_rules(
        stats=[stat("STR", [{"metric": "steps", "target": 10000}])],
        buffs=[
            {
                "id": "tired",
                "name": "Tired",
                "kind": "debuff",
                "when": {"metric": "sleep", "op": "<", "value": 360},
                "effects": [{"stat": "STR", "multiplier": 0.8}],
            },
            {
                "id": "pumped",
                "name": "Pumped",
                "kind": "buff",
                "when": {"metric": "workout", "op": ">=", "value": 30},
                "effects": [{"stat": "STR", "multiplier": 1.5}],
            },
        ],
    )
    metrics: Metrics = {
        day(0): {"steps": md(5000), "sleep": md(300), "workout": md(45)},
        day(1): {"steps": md(9000), "workout": md(45)},
    }
    ev = evaluate(rules, metrics, day(1))
    s0 = ev.days[0].stats["STR"]
    assert s0.base_value == 50.0
    assert s0.value == pytest.approx(60.0)  # 50 * 0.8 * 1.5
    assert [m.buff_id for m in s0.modifiers] == ["tired", "pumped"]
    s1 = ev.days[1].stats["STR"]
    assert s1.base_value == 90.0
    assert s1.value == 100.0  # 90 * 1.5 = 135 -> clamped
    assert s1.clamped
    assert [b.buff_id for b in ev.days[0].buffs] == ["tired", "pumped"]


def test_delta_7d() -> None:
    rules = make_rules(stats=[stat("STR", [{"metric": "steps", "target": 10000}])])
    metrics: Metrics = {day(0): {"steps": md(4000)}, day(7): {"steps": md(9000)}}
    ev = evaluate(rules, metrics, day(7))
    assert ev.days[0].stats["STR"].delta_7d == 40.0  # nothing 7 days before tracking -> 0
    assert ev.days[7].stats["STR"].delta_7d == 50.0  # 90 - 40


# --- XP, quests, per-stat levels -------------------------------------------------------------


def test_xp_rules_quests_and_stat_xp() -> None:
    rules = make_rules(
        xp=[
            {"id": "steps_xp", "metric": "steps", "per": 1000, "xp": 5, "stat": "STR", "daily_cap": 40},
            {"id": "sleep_xp", "metric": "sleep", "per": 60, "xp": 1},
        ],
        quests=[
            {
                "id": "walk",
                "title": "Walk",
                "stat": "STR",
                "metric": "steps",
                "op": ">=",
                "target": 8000,
                "xp": 50,
            },
            {"id": "rest", "title": "Rest", "metric": "screen_time", "op": "<=", "target": 120, "xp": 20},
            {
                "id": "weekend",
                "title": "Weekend",
                "metric": "steps",
                "op": ">=",
                "target": 1,
                "xp": 99,
                "weekdays": ["sat", "sun"],
            },
        ],
    )
    metrics: Metrics = {day(0): {"steps": md(9500), "sleep": md(430)}}
    d = evaluate(rules, metrics, day(0)).days[0]
    # steps: 9 * 5 = 45 -> cap 40 (STR); sleep: 7 * 1 = 7; quest walk 50 (STR); rest: no data -> not done
    assert [(e.source_type, e.source_id, e.xp, e.stat_id) for e in d.ledger] == [
        ("xp_rule", "steps_xp", 40, "STR"),
        ("xp_rule", "sleep_xp", 7, None),
        ("quest", "walk", 50, "STR"),
    ]
    assert d.xp_gained == 97
    assert d.total_xp == 97
    assert [(q.quest_id, q.completed, q.progress) for q in d.quests] == [
        ("walk", True, 9500),
        ("rest", False, 0.0),
    ]
    # Monday: the weekend quest is not scheduled
    assert "weekend" not in {q.quest_id for q in d.quests}
    s = d.stats["STR"]
    # stat XP 90 with 50/1.12: level 2 at 50, then 56 more -> level 2, 40 into level, 56 for next
    assert (s.xp, s.level, s.xp_into_level, s.xp_for_next_level) == (90, 2, 40, 56)
    assert (d.level, d.xp_into_level, d.xp_for_next_level) == (1, 97, 100)


def test_quest_lower_is_better_completes_with_data() -> None:
    rules = make_rules(
        quests=[{"id": "rest", "title": "Rest", "metric": "screen_time", "op": "<=", "target": 120, "xp": 20}]
    )
    d = evaluate(rules, {D0: {"screen_time": md(90)}}, D0).days[0]
    assert d.quests[0].completed and d.xp_gained == 20


# --- reasons ---------------------------------------------------------------------------


def test_reason_templating() -> None:
    rules = make_rules(
        buffs=[
            {
                "id": "sleep_deprived",
                "name": "Sleep Deprived",
                "kind": "debuff",
                "when": {"metric": "sleep", "op": "<", "value": 360},
                "effects": [{"stat": "STR", "multiplier": 0.8}],
                "reason": "Slept {value_hm} (< {target_hm}) [{value} vs {target} {metric}]",
            },
            {
                "id": "auto",
                "name": "Auto",
                "kind": "debuff",
                "when": {"metric": "sleep", "op": "<", "value": 360},
                "effects": [{"stat": "STR", "multiplier": 0.8}],
            },
        ]
    )
    metrics: Metrics = {D0: {"sleep": md(310)}}
    assert render_reason(rules.buffs[0], metrics, D0) == "Slept 5h 10m (< 6h) [310 vs 360 Sleep]"
    assert render_reason(rules.buffs[1], metrics, D0) == "Sleep 5h 10m < 6h"
    assert render_reason(rules.buffs[0], {}, D0) == "Slept no data (< 6h) [no data vs 360 Sleep]"


# --- streaks ----------------------------------------------------------------------------------


def test_streak_current_best_active_today() -> None:
    rules = make_rules(
        streaks=[{"id": "walker", "name": "Walker", "when": {"metric": "steps", "op": ">=", "value": 8000}}]
    )
    held = {0: True, 1: True, 2: False, 3: True, 4: True, 5: True, 6: False}
    metrics: Metrics = {day(i): {"steps": md(9000 if h else 1000)} for i, h in held.items()}
    ev = evaluate(rules, metrics, day(6))
    got = [(r.current, r.best, r.active_today) for r in (d.streaks["walker"] for d in ev.days)]
    # current = run up to and including the previous day; best includes today's run
    assert got == [
        (0, 1, True),
        (1, 2, True),
        (2, 2, False),
        (0, 2, True),
        (1, 2, True),
        (2, 3, True),
        (3, 3, False),
    ]


# --- achievements ---------------------------------------------------------------------------


def test_achievements_unlock_once_with_xp_and_progress() -> None:
    rules = make_rules(
        streaks=[{"id": "walker", "name": "Walker", "when": {"metric": "steps", "op": ">=", "value": 8000}}],
        achievements=[
            {
                "id": "total",
                "title": "T",
                "xp": 10,
                "criterion": {"total": {"metric": "steps", "gte": 20000}},
            },
            {
                "id": "count",
                "title": "C",
                "criterion": {"total": {"metric": "steps", "field": "count", "gte": 2}},
            },
            {"id": "streak", "title": "S", "xp": 5, "criterion": {"streak": {"id": "walker", "gte": 2}}},
            {"id": "stat", "title": "St", "criterion": {"stat": {"id": "STR", "gte": 92}}},
            {
                "id": "days",
                "title": "D",
                "criterion": {"days": {"when": {"metric": "steps", "op": ">=", "value": 1}, "gte": 4}},
            },
        ],
    )
    metrics: Metrics = {day(0): {"steps": md(9000)}, day(1): {"steps": md(9500)}, day(2): {"steps": md(3000)}}
    ev = evaluate(rules, metrics, day(2))
    a = ev.achievements
    assert (a["total"].unlocked_on, a["total"].progress) == (day(2), 1.0)  # 9000 + 9500 + 3000 = 21500
    assert a["count"].unlocked_on == day(1)
    assert a["streak"].unlocked_on == day(1)
    assert a["stat"].unlocked_on == day(1)  # day0 = 90 < 92, day1 = 95 >= 92
    assert (a["days"].unlocked_on, a["days"].progress) == (None, 0.75)  # 3 of 4 days
    # XP granted exactly once, on the unlock day
    granted = [
        (d.day, e.source_id, e.xp) for d in ev.days for e in d.ledger if e.source_type == "achievement"
    ]
    assert granted == [(day(1), "streak", 5), (day(2), "total", 10)]


def test_level_achievements_cascade_on_the_same_day() -> None:
    rules = make_rules(
        xp=[{"id": "steps_xp", "metric": "steps", "per": 1, "xp": 100}],
        achievements=[
            {"id": "lvl3", "title": "L3", "xp": 0, "criterion": {"level": {"gte": 3}}},
            {"id": "lvl2", "title": "L2", "xp": 115, "criterion": {"level": {"gte": 2}}},
        ],
    )
    # 100 XP -> level 2 -> lvl2 unlocks (+115 = 215) -> level 3 -> lvl3 unlocks the same day
    ev = evaluate(rules, {D0: {"steps": md(1)}}, D0)
    assert ev.achievements["lvl2"].unlocked_on == D0
    assert ev.achievements["lvl3"].unlocked_on == D0
    assert (ev.days[0].level, ev.days[0].total_xp) == (3, 215)


def test_achievement_progress_before_unlock() -> None:
    rules = make_rules(achievements=[{"id": "lvl5", "title": "L5", "criterion": {"level": {"gte": 5}}}])
    ev = evaluate(rules, {}, D0)
    assert ev.achievements["lvl5"].progress == 0.2  # level 1 of 5
    assert ev.achievements["lvl5"].unlocked_on is None


# --- titles ---------------------------------------------------------------------------------


def test_titles_first_match_and_top_stat() -> None:
    rules = make_rules(
        character={
            "name": "T",
            "titles": [
                {"min_level": 2, "top_stat": "INT", "title": "Mage"},
                {"min_level": 2, "title": "Adept"},
                {"min_level": 1, "top_stat": "STR", "title": "Brute"},
            ],
        },
        stats=[
            stat("STR", [{"metric": "steps", "target": 10000}]),
            stat("INT", [{"metric": "learning", "target": 60}]),
        ],
        xp=[{"id": "learn_xp", "metric": "learning", "per": 1, "xp": 10}],
    )
    metrics: Metrics = {
        day(0): {"steps": md(5000)},  # STR top, level 1 -> Brute
        day(1): {"steps": md(1000), "learning": md(30)},  # level 4, INT 50 > STR 10 -> Mage
        day(2): {"steps": md(9000), "learning": md(30)},  # STR 90 > INT 50 -> Adept
    }
    ev = evaluate(rules, metrics, day(2))
    assert [d.title for d in ev.days] == ["Brute", "Mage", "Adept"]
    assert evaluate(rules, {}, day(0)).days[0].title == DEFAULT_TITLE  # all stats 0: no top stat


def test_condition_on_comparison_object() -> None:
    cond = Comparison(metric="steps", op=">", value=1)
    assert eval_condition(cond, {D0: {"steps": md(2)}}, D0)


# --- fix round 1: boundaries and precision (§7 / §7.1 items 9, 10) ---------------------------


def test_level_boundary_exact_xp_levels_up_with_zero_into_it() -> None:
    # base 1, growth 1: every level costs 1 XP, so 999 XP is exactly level 1000 with 0 into it
    assert level_for_xp(999, 1, 1) == (1000, 0, 0)  # the cap: 0/0 progress (decision 0011)
    assert level_for_xp(998, 1, 1) == (999, 0, 1)
    # the cumulative cost of level n is reached exactly -> level n, 0 XP into it
    assert level_for_xp(100 + 115 + 132, 100, 1.15) == (4, 0, 152)
    assert level_for_xp(100 + 115 + 132 - 1, 100, 1.15) == (3, 131, 132)


def test_level_cost_rounds_half_up() -> None:
    assert xp_to_next_level(1, 2.5, 1) == 3  # round half up, not banker's rounding (2)
    assert xp_to_next_level(1, 0.4, 1) == 1  # every level costs at least 1 XP


@pytest.mark.parametrize(
    ("raw", "per", "xp", "cap", "expected"),
    [
        (0.999999998, 1, 1, None, 0),  # a real shortfall (2e-9 > the 1e-9 epsilon) is not a full unit
        (0.7 + 0.1, 0.1, 1, None, 8),  # 7.999999999999999 tenths: float noise, 8 full units
        (1e-6 * 3, 1e-6, 2, None, 6),
        (10, 1e-6, 1, 10, 10),  # 10,000,000 units, capped to 10
        (1e300, 1e-6, 1_000_000, 50, 50),  # huge quotient: capped before multiplying
        (1e308, 1e-6, 1_000_000, None, MAX_XP_PER_RULE_DAY),  # quotient overflows to inf
        (float("nan"), 1, 1, None, 0),
        (0, 1, 5, None, 0),
    ],
)
def test_xp_for_rule_precision_and_overflow(
    raw: float, per: float, xp: int, cap: int | None, expected: int
) -> None:
    assert xp_for_rule(raw, per, xp, cap) == expected


def test_full_units_floors() -> None:
    assert full_units(2999, 1000) == 2
    assert full_units(3000, 1000) == 3
    assert full_units(0.3, 0.1) == 3


@pytest.mark.parametrize(
    ("lhs", "op", "rhs", "expected"),
    [
        (359.9999999, "<", 360, True),  # strict: a real difference counts
        (359.9999999, "<=", 360, True),
        (360 * (1 + 1e-10), "<=", 360, True),  # within 1e-9 relative: equal
        (360 * (1 + 1e-10), ">", 360, True),  # but `>` stays strict
        (360 * (1 + 1e-10), "==", 360, True),
        (360 * (1 + 1e-10), "!=", 360, False),
        (360 * (1 - 1e-10), ">=", 360, True),
        (360 * (1 - 1e-8), ">=", 360, False),  # outside the tolerance
        (1e-10, "==", 0, False),  # relative, not absolute
        (1e-10, ">", 0, True),
        (0, "==", 0, True),
        (-0.0, ">=", 0, True),
    ],
)
def test_compare_tolerance_is_relative_and_strict_ops_stay_strict(
    lhs: float, op: Any, rhs: float, expected: bool
) -> None:
    assert compare(lhs, op, rhs) is expected


def test_stat_achievement_uses_unrounded_value() -> None:
    # one input at 39,999 / 50,000 -> 79.998, which must NOT satisfy `stat >= 80`
    rules = make_rules(
        stats=[stat("STR", [{"metric": "steps", "target": 50000}])],
        achievements=[{"id": "s80", "title": "80", "criterion": {"stat": {"id": "STR", "gte": 80}}}],
    )
    ev = evaluate(rules, {D0: {"steps": md(39_999)}}, D0 + timedelta(days=1))
    assert ev.days[0].stats["STR"].value == pytest.approx(79.998)
    assert ev.achievements["s80"].unlocked_on is None
    assert ev.achievements["s80"].progress == pytest.approx(79.998 / 80)
    ev = evaluate(rules, {D0: {"steps": md(40_000)}}, D0 + timedelta(days=1))
    assert ev.achievements["s80"].unlocked_on == D0


def test_quest_and_buff_thresholds_use_tolerance() -> None:
    rules = make_rules(
        quests=[{"id": "q", "title": "Q", "metric": "sleep", "op": ">=", "target": 0.3, "xp": 1}],
        buffs=[
            {
                "id": "short",
                "name": "Short",
                "kind": "debuff",
                "when": {"metric": "sleep", "op": "<", "value": 0.3},
                "effects": [{"stat": "STR", "multiplier": 0.9}],
            }
        ],
    )
    ev = evaluate(rules, {D0: {"sleep": md(0.1 + 0.2)}}, D0 + timedelta(days=1))
    assert ev.days[0].quests[0].completed  # 0.30000000000000004 >= 0.3
    assert ev.days[0].buffs == []  # and not strictly below 0.3


# --- fix round 1: titles (§7.1 item 6) --------------------------------------------------------


def test_title_respects_min_level_and_falls_back_to_novice() -> None:
    rules = make_rules(character={"name": "T", "titles": [{"min_level": 3, "title": "Veteran only"}]})
    ev = evaluate(rules, {D0: {"steps": md(10_000)}}, D0)
    assert ev.days[0].level == 1
    assert ev.days[0].title == DEFAULT_TITLE
    assert title_for(rules, 3, {"STR": 0.0}) == "Veteran only"
    top = make_rules(
        character={"name": "T", "titles": [{"min_level": 1, "top_stat": "STR", "title": "Brute"}]}
    )
    assert title_for(top, 5, {"STR": 0.0}) == DEFAULT_TITLE  # top stat must be > 0
    assert title_for(top, 5, {"STR": 1e-9}) == "Brute"


# --- fix round 1: incomplete current day (decision 0005, §7.1 item 12) -------------------------


def _two_input_rules() -> Any:
    return make_rules(
        stats=[
            stat(
                "STR",
                [
                    {"metric": "steps", "target": 10000, "weight": 1},
                    {"metric": "workout", "target": 30, "weight": 1},
                ],
                window=7,
            )
        ]
    )


def test_today_inputs_without_data_are_skipped() -> None:
    rules = _two_input_rules()
    full = {"steps": md(10_000), "workout": md(30)}
    metrics: dict[date, dict[str, Any]] = {day(i): dict(full) for i in range(7)}
    metrics[day(7)] = {"steps": md(10_000)}  # morning: steps synced, workout not yet
    ev = evaluate(rules, metrics, day(7))
    today = ev.days[-1].stats["STR"]
    assert today.daily_score == pytest.approx(100.0)  # workout ignored, not counted as 0
    assert today.value == pytest.approx(100.0)
    assert today.delta_7d == pytest.approx(0.0)  # no morning sag
    workout = next(i for i in today.inputs if i.metric == "workout")
    assert workout.skipped and workout.note == "no data yet today, ignored"
    assert any("yet today" in line for line in today.explanation)
    assert today.window_missing_zero == {}

    # the same day evaluated as a past day (clock moved on) uses `missing: zero`
    past = evaluate(rules, metrics, day(8)).days[7].stats["STR"]
    assert past.daily_score == pytest.approx(50.0)
    assert past.window_missing_zero == {"workout": 1}


def test_today_without_any_stat_data_keeps_the_previous_window() -> None:
    rules = _two_input_rules()
    metrics: dict[date, dict[str, Any]] = {
        day(0): {"steps": md(10_000), "workout": md(30)},  # 100
        day(1): {"steps": md(5_000), "workout": md(30)},  # 75
        day(2): {"sleep": md(480)},  # today: no STR input has data yet
    }
    s = evaluate(rules, metrics, day(2)).days[-1].stats["STR"]
    assert s.daily_score is None
    assert s.window_days_with_data == 2
    assert s.value == pytest.approx(87.5)  # mean of the previous days, today left out
    assert s.window_missing_zero == {}


def test_default_rules_stats_do_not_drop_in_the_morning() -> None:
    rules = parse_rules(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))
    every_day = {
        "steps": md(9_000),
        "workout": md(40),
        "sleep": md(450),
        "resting_hr": md(55),
        "hrv": md(60),
        "coding_time": md(120),
        "commit": md(3),
        "learning": md(30),
        "deep_work": md(120),
        "screen_time": md(180),
        "co2": md(700),
    }
    metrics: dict[date, dict[str, Any]] = {day(i): dict(every_day) for i in range(14)}
    # morning of day 14: only last night's sleep and the resting heart rate have arrived
    metrics[day(14)] = {"sleep": md(450), "resting_hr": md(55)}
    ev = evaluate(rules, metrics, day(14))
    yesterday, today = ev.days[-2].stats, ev.days[-1].stats
    for sid in ("STR", "INT", "FOCUS", "ENV"):  # no input has data yet: today is left out
        assert today[sid].daily_score is None, sid
        assert today[sid].base_value == pytest.approx(yesterday[sid].base_value), sid
    # VIT has data (sleep 450/480, resting HR on target); the pending HRV input is ignored
    assert today["VIT"].daily_score == pytest.approx(100 * (0.5 * 450 / 480 + 0.25 * 1) / 0.75)


# --- fix round 1: a buff driven by yesterday (orchestrator review) -----------------------------


def test_default_momentum_buff_is_active_in_the_morning_with_sleep_deprived() -> None:
    rules = parse_rules(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))
    momentum = next(b for b in rules.buffs if b.id == "momentum")
    assert momentum.kind == "buff"
    assert {e.stat: e.multiplier for e in momentum.effects} == {"STR": 1.05, "VIT": 1.05}
    metrics: Metrics = {
        day(0): {"workout": md(45), "steps": md(8_000)},
        day(1): {"sleep": md(300)},  # morning: a short night, nothing else yet
    }
    ev = evaluate(rules, metrics, day(1))
    active = {b.buff_id: b for b in ev.days[-1].buffs}
    assert {"momentum", "sleep_deprived"} <= set(active)
    assert active["momentum"].reason == "Yesterday's 45m workout keeps you going"
    assert [m.buff_id for m in ev.days[-1].stats["STR"].modifiers] == ["momentum"]
    # a 20-minute workout yesterday is not enough
    metrics = {day(0): {"workout": md(20)}, day(1): {"sleep": md(300)}}
    assert "momentum" not in {b.buff_id for b in evaluate(rules, metrics, day(1)).days[-1].buffs}


# --- fix round 2 (Codex round-2 review, decision 0011) ----------------------------------------


def test_one_day_window_keeps_yesterday_when_today_has_no_data_yet() -> None:
    # finding 1: a valid one-day Strength window; both inputs on target yesterday, neither today
    rules = make_rules(
        stats=[
            stat(
                "STR",
                [
                    {"metric": "steps", "target": 10000, "weight": 1},
                    {"metric": "workout", "target": 30, "weight": 1},
                ],
                window=1,
            )
        ]
    )
    metrics: Metrics = {day(0): {"steps": md(10_000), "workout": md(30)}, day(1): {"sleep": md(480)}}
    ev = evaluate(rules, metrics, day(1))
    yesterday, today = ev.days[-2].stats["STR"], ev.days[-1].stats["STR"]
    assert yesterday.base_value == pytest.approx(100.0)
    assert today.daily_score is None
    assert today.window_excludes_today
    assert today.base_value == pytest.approx(100.0)  # yesterday's value, not 0
    assert today.value == pytest.approx(100.0)
    assert today.window_days_with_data == 1
    assert today.delta_7d == pytest.approx(100.0)  # 7 days ago is before tracking (0)
    assert "STR shows yesterday's score until today's data arrives" in today.explanation
    # the same day once it is in the past: the configured semantics, a day without data -> 0
    past = evaluate(rules, metrics, day(2)).days[1].stats["STR"]
    assert not past.window_excludes_today
    assert past.base_value == pytest.approx(0.0)


def test_today_without_data_does_not_take_a_calendar_slot() -> None:
    # a 3-day window today covers the previous 3 days (day 1..3), not day 2..4 with today empty
    rules = make_rules(stats=[stat("STR", [{"metric": "steps", "target": 10000}], window=3)])
    metrics: Metrics = {
        day(0): {"steps": md(10_000)},  # 100: outside both windows
        day(1): {"steps": md(2_000)},  # 20: only inside the window that leaves today out
        day(2): {"steps": md(4_000)},  # 40
        day(3): {"steps": md(6_000)},  # 60
    }
    s = evaluate(rules, metrics, day(4)).days[-1].stats["STR"]
    assert s.window_excludes_today
    assert s.window_days_with_data == 3
    assert s.base_value == pytest.approx(40.0)  # (20 + 40 + 60) / 3
    # once day 4 has data it is back in its own window: (40 + 60 + 80) / 3
    metrics[day(4)] = {"steps": md(8_000)}
    s = evaluate(rules, metrics, day(4)).days[-1].stats["STR"]
    assert not s.window_excludes_today
    assert s.base_value == pytest.approx(60.0)


@pytest.mark.parametrize(
    ("raw", "per", "xp", "cap", "expected"),
    [
        (99_999_999.99995, 1, 1, None, 99_999_999),  # 5e-5 short: far above the 1e-9 epsilon
        (0.3, 0.1, 1, None, 3),  # the decimal values: 0.3 is three tenths
        (2.9999999999999996, 1, 1, None, 3),  # 4e-16 short: within the epsilon (decision 0011 amended)
        (2, 1e-6, 1000, None, 2_000_000_000),  # fits BIGINT: no clamp below 10^12
        (10, 1e-6, 1_000_000, None, 10**12),  # 10^13 -> clamped at 10^12 (decision 0011)
        (10, 1e-6, 1, 10, 10),
        (float("inf"), 1, 1, None, 10**12),
        (float("inf"), 1, 1, 7, 7),
    ],
)
def test_xp_floor_epsilon_and_clamped_at_10_to_the_12(
    raw: float, per: float, xp: int, cap: int | None, expected: int
) -> None:
    assert MAX_XP_PER_RULE_DAY == 10**12
    assert xp_for_rule(raw, per, xp, cap) == expected


@pytest.mark.parametrize(
    ("raw", "per", "xp", "cap", "expected"),
    [
        # floor(value / per + 1e-9), decision 0011 amended
        (0.7 + 0.1, 0.1, 1, None, 8),
        (99_999_999.99995, 1, 1, None, 99_999_999),
        (1 - 1e-9 / 2, 1, 1, None, 1),  # 5e-10 short: within the epsilon
        (1 - 2e-9, 1, 1, None, 0),  # 2e-9 short: a real shortfall
        (-0.1, 0.1, 1, None, 0),  # negative values give 0 ...
        (-1e-12, 1e-6, 1, None, 0),  # ... even when the epsilon would lift the quotient
        # cap / clamp interplay: the epsilon-floored units feed `daily_cap`, then the 10^12 clamp
        (0.7 + 0.1, 0.1, 10, 80, 80),  # 8 units x 10 = 80, exactly the cap
        (0.7 + 0.1, 0.1, 10, 75, 75),  # 80 > cap 75
        (0.7 + 0.1, 0.1, 10, 1000, 80),  # under the cap: the epsilon's 8th unit counts
        (0.7 + 0.1, 1e-6, 10**7, None, 10**12),  # 800,000 units x 10^7 = 8 x 10^12 -> clamp 10^12
        (0.7 + 0.1, 1e-6, 10**7, 10**13, 10**12),  # a cap above 10^12 does not lift the clamp
        (0.7 + 0.1, 1e-6, 10**6, None, 800_000_000_000),  # 8 x 10^11: below the clamp, exact
    ],
)
def test_xp_floor_epsilon_cases(raw: float, per: float, xp: int, cap: int | None, expected: int) -> None:
    assert xp_for_rule(raw, per, xp, cap) == expected


def test_full_units_epsilon_is_absolute_on_the_quotient() -> None:
    assert full_units(0.7 + 0.1, 0.1) == 8
    assert full_units(99_999_999.99995, 1) == 99_999_999
    # absolute, not relative: a 5e-5 shortfall stays short even on a quotient of 10^8
    assert full_units(100_000_000 - 5e-5, 1) == 99_999_999


def test_exact_floor_in_an_evaluation() -> None:
    rules = make_rules(xp=[{"id": "x", "metric": "steps", "per": 1, "xp": 1}])
    ev = evaluate(rules, {D0: {"steps": md(99_999_999.99995)}}, D0)
    assert ev.days[0].ledger[0].xp == 99_999_999
    rules = make_rules(xp=[{"id": "x", "metric": "steps", "per": 0.1, "xp": 1}])
    ev = evaluate(rules, {D0: {"steps": md(0.7 + 0.1)}}, D0)
    assert ev.days[0].ledger[0].xp == 8


def test_not_equal_is_exactly_not_equal() -> None:
    # decision 0011: `!=` is `not ==`, sharing its tolerance
    for lhs, rhs in [(100, 100.00000001), (100, 100), (100, 101), (0.1 + 0.2, 0.3), (1e-10, 0)]:
        assert compare(lhs, "!=", rhs) is (not compare(lhs, "==", rhs))
    assert compare(100, "!=", 100.00000001) is False
    assert compare(100, "!=", 101) is True


def test_level_cap_shows_zero_progress() -> None:
    # base 1, growth 1: level 1000 at 999 XP; more XP stays level 1000 with 0/0 progress
    assert level_for_xp(999, 1, 1) == (1000, 0, 0)
    assert level_for_xp(1000, 1, 1) == (1000, 0, 0)
    assert level_for_xp(10**15, 1, 1) == (1000, 0, 0)
    rules = make_rules(
        leveling={"base_xp": 1, "growth": 1, "stat_base_xp": 1, "stat_growth": 1},
        xp=[{"id": "x", "metric": "steps", "per": 1, "xp": 1, "stat": "STR"}],
    )
    d = evaluate(rules, {D0: {"steps": md(5000)}}, D0).days[0]
    assert (d.level, d.xp_into_level, d.xp_for_next_level, d.total_xp) == (1000, 0, 0, 5000)
    s = d.stats["STR"]
    assert (s.level, s.xp_into_level, s.xp_for_next_level, s.xp) == (1000, 0, 0, 5000)


def test_level_cost_is_exact_up_to_10_to_the_15_and_clamped_above() -> None:
    assert xp_to_next_level(50, 1, 2) == 2**49  # 562,949,953,421,312: exact
    assert xp_to_next_level(51, 1, 2) == 10**15  # 2^50 > 10^15: clamped
    assert xp_to_next_level(52, 1, 2) == 10**15
    # exact on the decimal values: 100 * 1.15^2 = 132.25 -> 132; 100 * 1.15^3 = 152.0875 -> 152
    assert [xp_to_next_level(n, 100, 1.15) for n in (3, 4)] == [132, 152]
    # 1.5 * 1.1^1 = 1.65 -> 2; 5 * 1.1^1 = 5.5 -> 6 (half up, exact although 1.1 is not a binary float)
    assert xp_to_next_level(2, 1.5, 1.1) == 2
    assert xp_to_next_level(2, 5, 1.1) == 6
    # cumulative thresholds use the exact costs
    total = sum(xp_to_next_level(n, 100, 1.2) for n in range(1, 30))
    assert level_for_xp(total, 100, 1.2) == (30, 0, xp_to_next_level(30, 100, 1.2))
    assert level_for_xp(total - 1, 100, 1.2)[0] == 29


def _long_horizon_rules() -> Any:
    return make_rules(
        leveling={"base_xp": 100, "growth": 1.15, "stat_base_xp": 50, "stat_growth": 1.12},
        streaks=[
            # holds on every day without data
            {
                "id": "idle",
                "name": "Idle",
                "when": {"metric": "steps", "op": ">=", "value": 1, "missing": True},
            },
            {"id": "walker", "name": "Walker", "when": {"metric": "steps", "op": ">=", "value": 8000}},
        ],
        achievements=[
            {"id": "s450", "title": "S450", "xp": 1000, "criterion": {"streak": {"id": "idle", "gte": 450}}},
            {
                "id": "d700",
                "title": "D700",
                "xp": 500,
                "criterion": {
                    "days": {"when": {"metric": "steps", "op": "<", "value": 1, "missing": True}, "gte": 700}
                },
            },
            {"id": "lvl8", "title": "L8", "xp": 7, "criterion": {"level": {"gte": 8}}},
            {"id": "never", "title": "N", "xp": 9, "criterion": {"streak": {"id": "walker", "gte": 3}}},
        ],
    )


@pytest.mark.parametrize("n", [0, 300, 449, 450, 451, 500, 700, 703, 900, 1500])
def test_far_future_days_match_a_full_day_by_day_evaluation(n: int) -> None:
    # finding 3: XP from streak/days achievements unlocking after the old 400-day shortcut
    rules = _long_horizon_rules()
    metrics: Metrics = {D0: {"steps": md(9000)}, day(1): {"steps": md(9000)}}
    target = day(1 + n)
    fast = evaluate(rules, metrics, day(1), target)
    full = evaluate(rules, metrics, day(1), target, fast_forward=False)
    assert fast.days[-1].day == full.days[-1].day == target
    a, b = fast.days[-1], full.days[-1]
    assert (a.total_xp, a.level, a.xp_into_level, a.xp_for_next_level, a.title) == (
        b.total_xp,
        b.level,
        b.xp_into_level,
        b.xp_for_next_level,
        b.title,
    )
    assert a.streaks == b.streaks
    assert {k: (v.value, v.delta_7d, v.level) for k, v in a.stats.items()} == {
        k: (v.value, v.delta_7d, v.level) for k, v in b.stats.items()
    }
    assert [x.buff_id for x in a.buffs] == [x.buff_id for x in b.buffs]
    assert fast.achievements == full.achievements


def test_day_500_includes_the_450_day_streak_achievement() -> None:
    rules = _long_horizon_rules()
    metrics: Metrics = {D0: {"steps": md(9000)}}
    ev = evaluate(rules, metrics, D0, day(500))
    last = ev.days[-1]
    # idle holds every day (day 0: 9000 steps; later: no data, missing: true): 450 days after day 449
    assert ev.achievements["s450"].unlocked_on == day(449)
    assert last.total_xp >= 1000
    assert last.streaks["idle"].current == 500  # days 0..499
    # day by day up to FAST_FORWARD_AFTER_DAYS after the natural range, then only unlock days + target
    assert len(ev.days) < 410


def test_far_future_day_is_fast() -> None:
    rules = _long_horizon_rules()
    ev = evaluate(rules, {D0: {"steps": md(9000)}}, D0, date(9999, 12, 31))
    assert ev.days[-1].day == date(9999, 12, 31)
    assert ev.achievements["s450"].unlocked_on == day(449)
    assert ev.achievements["d700"].unlocked_on == day(700)  # steps < 1 holds from day 1 on


def test_data_far_after_today_is_ignored_even_inside_an_extended_range() -> None:
    rules = make_rules(xp=[{"id": "x", "metric": "steps", "per": 1000, "xp": 1}])
    metrics: Metrics = {D0: {"steps": md(1000)}, day(MAX_FUTURE_DAYS + 5): {"steps": md(9000)}}
    ev = evaluate(rules, metrics, D0, day(MAX_FUTURE_DAYS + 10))
    assert ev.days[-1].total_xp == 1  # the bad-clock day never counts
