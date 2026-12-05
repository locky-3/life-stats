"""Evaluator unit tests. Every expectation is computed by hand in the comments."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from statquest.engine.evaluator import (
    DEFAULT_TITLE,
    MAX_FUTURE_DAYS,
    Metrics,
    compare,
    day_range,
    eval_condition,
    evaluate,
    input_score,
    level_for_xp,
    render_reason,
    score_stat_day,
    xp_for_rule,
    xp_to_next_level,
)
from statquest.engine.rules import Comparison, StatInputRule
from tests.engine.conftest import make_rules, md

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
    level, _, _ = level_for_xp(10**12, 1, 1)
    assert level == 999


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
        (0.1 + 0.2, ">", 0.3, False),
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
    assert s.base_value == pytest.approx(66.67)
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
    assert s0.value == 60.0  # 50 * 0.8 * 1.5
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
