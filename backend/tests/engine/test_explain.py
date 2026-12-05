"""Explanations ("why is my VIT low?") and formatting helpers."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from statquest.engine.evaluator import Metrics, evaluate
from statquest.engine.fmt import fmt_hm, fmt_num, fmt_value, metric_label
from tests.engine.conftest import make_rules, md

D0 = date(2026, 3, 2)


@pytest.mark.parametrize(
    ("minutes", "text"),
    [(310, "5h 10m"), (480, "8h"), (45, "45m"), (0, "0m"), (59.6, "1h"), (-90, "-1h 30m")],
)
def test_fmt_hm(minutes: float, text: str) -> None:
    assert fmt_hm(minutes) == text


def test_fmt_helpers() -> None:
    assert fmt_num(1234.0) == "1,234"
    assert fmt_num(5.25) == "5.2" or fmt_num(5.25) == "5.3"
    assert fmt_num(-0.0) == "0"
    assert fmt_value(1250, "ppm") == "1,250 ppm"
    assert fmt_value(310, "minutes") == "5h 10m"
    assert fmt_value(3, "minutes", "count") == "3"
    assert fmt_value(4.5, "score") == "4.5/5"
    assert fmt_value(12, "reps") == "12 reps"
    assert metric_label("resting_hr") == "Resting HR"
    assert metric_label("custom.push_ups") == "Push ups"


def test_explanation_answers_why_is_my_stat_low() -> None:
    rules = make_rules(
        stats=[
            {
                "id": "VIT",
                "name": "Vitality",
                "window_days": 7,
                "inputs": [
                    {"metric": "sleep", "target": 480, "weight": 0.5},
                    {"metric": "hrv", "field": "avg", "target": 60, "weight": 0.5, "missing": "skip"},
                ],
            }
        ],
        buffs=[
            {
                "id": "sleep_deprived",
                "name": "Sleep Deprived",
                "kind": "debuff",
                "when": {"metric": "sleep", "op": "<", "value": 360},
                "effects": [{"stat": "VIT", "multiplier": 0.8}],
                "reason": "Slept {value_hm} (< 6h)",
            }
        ],
    )
    today = D0 + timedelta(days=6)
    metrics: Metrics = {
        D0: {"hrv": md(60)},  # no sleep data -> counts as 0
        D0 + timedelta(days=1): {"hrv": md(60)},
        today: {"sleep": md(310)},  # 5h 10m, no hrv -> skipped
    }
    s = evaluate(rules, metrics, today).days[-1].stats["VIT"]
    text = s.explanation
    assert "Sleep 5h 10m vs target 8h → 65% of this input" in text
    assert "No HRV (avg) data today → this input is ignored" in text
    assert "Today's score: 64.6/100" in text  # 310/480 = 0.6458, hrv skipped
    assert "Debuff Sleep Deprived: \u00d70.8 (Slept 5h 10m (< 6h))" in text
    assert "7-day average pulled down by 2 day(s) without Sleep data (counted as 0)" in text
    assert "4 of the last 7 days had no data and are left out of the average" in text
    assert text[0].startswith("VIT is ")


def test_explanation_lower_is_better_clamp_and_no_data() -> None:
    rules = make_rules(
        stats=[
            {
                "id": "ENV",
                "name": "Environment",
                "window_days": 1,
                "inputs": [{"metric": "co2", "field": "avg", "target": 800, "direction": "lower_is_better"}],
            }
        ],
        buffs=[
            {
                "id": "fresh",
                "name": "Fresh",
                "kind": "buff",
                "when": {"metric": "co2", "field": "avg", "op": "<", "value": 600},
                "effects": [{"stat": "ENV", "multiplier": 1.5}],
            }
        ],
    )
    metrics: Metrics = {D0: {"co2": md(1000)}, D0 + timedelta(days=1): {"co2": md(500)}}
    ev = evaluate(rules, metrics, D0 + timedelta(days=2))
    first, second, third = (d.stats["ENV"].explanation for d in ev.days)
    assert "CO2 (avg) 1,000 ppm vs target ≤ 800 ppm → 80% of this input" in first
    assert "Capped at 100" in second
    assert "Buff Fresh: \u00d71.5 (CO2 500 ppm < 600 ppm)" in second
    assert "No ENV data today yet, so today does not count toward the average" in third
