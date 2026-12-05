"""Plain-language explanations for `StatBreakdown.explanation` ("why is my VIT low?")."""

from __future__ import annotations

from typing import TYPE_CHECKING

from statquest.engine.fmt import fmt_num, fmt_pct, fmt_value, metric_label

if TYPE_CHECKING:
    from statquest.engine.evaluator import InputResult, StatDayResult
    from statquest.engine.rules import StatRule


_TIMES = "\u00d7"  # multiplication sign


def _mult(m: float) -> str:
    return f"{_TIMES}{m:g}"


def _input_line(inp: InputResult) -> str:
    label = metric_label(inp.metric)
    if inp.field != "sum":
        label += f" ({inp.field})"
    if inp.raw_value is None:
        if inp.skipped and inp.missing == "zero":
            return f"No {label} data yet today → ignored until it arrives"
        if inp.skipped:
            return f"No {label} data today → this input is ignored"
        return f"No {label} data today → counts as 0"
    target = fmt_value(inp.target, inp.unit, inp.field)
    if inp.direction == "lower_is_better":
        target = f"≤ {target}"
    raw = fmt_value(inp.raw_value, inp.unit, inp.field)
    return f"{label} {raw} vs target {target} → {fmt_pct(inp.score)} of this input"


def explain_stat(stat: StatRule, r: StatDayResult) -> list[str]:
    """Bullets ordered from the headline to the details."""
    out: list[str] = []
    if r.window_days > 1:
        window = f"{r.window_days}-day average"
    else:
        window = "yesterday's score" if r.window_excludes_today else "today's score"
    if r.modifiers:
        mods = " ".join(_mult(m.multiplier) for m in r.modifiers)
        out.append(f"{stat.id} is {fmt_num(r.value)}: {window} {fmt_num(r.base_value)}, then {mods}")
    else:
        if r.window_days > 1:
            out.append(f"{stat.id} is {fmt_num(r.value)}: the {window} of your daily {stat.id} scores")
        else:
            out.append(f"{stat.id} is {fmt_num(r.value)}: {window}")

    if r.daily_score is None and r.window_excludes_today:
        out.append(f"No {stat.id} data today yet, so today does not count toward the average")
        if r.window_days == 1:
            out.append(f"{stat.id} shows yesterday's score until today's data arrives")
    elif r.daily_score is None:
        out.append(f"No {stat.id} data on this day, so it does not count toward the average")
    else:
        for inp in r.inputs:
            out.append(_input_line(inp))
        out.append(f"Today's score: {fmt_num(r.daily_score)}/100")
        scored = [i for i in r.inputs if not i.skipped]
        weakest = min(scored, key=lambda i: i.score, default=None)
        if len(scored) > 1 and weakest is not None and weakest.score < 1:
            out.append(
                f"Biggest opportunity: {metric_label(weakest.metric)} ({fmt_pct(weakest.score)} of target)"
            )

    if r.window_days > 1:
        if r.window_days_with_data == 0:
            span = "previous" if r.window_excludes_today else "last"
            out.append(f"No data in the {span} {r.window_days} days, so {stat.id} is 0")
        else:
            out.append(
                f"{r.window_days}-day average: {fmt_num(r.base_value)} "
                f"over {r.window_days_with_data} day(s) with data"
            )
            gaps = r.window_days - r.window_days_with_data
            if gaps:
                out.append(
                    f"{gaps} of the last {r.window_days} days had no data and are left out of the average"
                )
        for metric, n in sorted(r.window_missing_zero.items()):
            out.append(
                f"{r.window_days}-day average pulled down by {n} day(s) without {metric_label(metric)} "
                "data (counted as 0)"
            )

    for m in r.modifiers:
        kind = "Debuff" if m.kind == "debuff" else "Buff"
        out.append(f"{kind} {m.name}: {_mult(m.multiplier)} ({m.reason})")
    if r.clamped:
        out.append("Capped at 100")
    if abs(r.delta_7d) >= 0.5:
        direction = "Up" if r.delta_7d > 0 else "Down"
        out.append(f"{direction} {fmt_num(abs(r.delta_7d))} vs 7 days ago")
    return out
