"""Small, pure formatting helpers shared by the evaluator and the explanations."""

from __future__ import annotations

from statquest.contracts import METRIC_KINDS

_LABELS = {
    "steps": "Steps",
    "workout": "Workout",
    "distance": "Distance",
    "active_energy": "Active energy",
    "sleep": "Sleep",
    "resting_hr": "Resting HR",
    "hrv": "HRV",
    "commit": "Commits",
    "pull_request": "Pull requests",
    "coding_time": "Coding time",
    "learning": "Learning",
    "screen_time": "Screen time",
    "deep_work": "Deep work",
    "music_listen": "Music",
    "co2": "CO2",
    "temperature": "Temperature",
    "humidity": "Humidity",
    "mood": "Mood",
}

_UNIT_SUFFIX = {
    "count": "",
    "meters": " m",
    "kcal": " kcal",
    "bpm": " bpm",
    "ms": " ms",
    "ppm": " ppm",
    "celsius": " °C",
    "percent": "%",
    "score": "/5",
}


def metric_label(kind: str) -> str:
    """Human name of a metric kind, e.g. `resting_hr` -> "Resting HR", `custom.push_ups` -> "Push ups"."""
    if kind in _LABELS:
        return _LABELS[kind]
    name = kind.removeprefix("custom.").replace("_", " ").strip()
    return name[:1].upper() + name[1:] if name else kind


def unit_for(kind: str, fallback: str = "") -> str:
    mk = METRIC_KINDS.get(kind)
    return mk.unit if mk else fallback


def fmt_num(value: float) -> str:
    """1234.0 -> "1,234"; 5.25 -> "5.3"; -0.0 -> "0"."""
    if abs(value - round(value)) < 1e-9:
        return f"{round(value):,}"
    return f"{value:,.1f}"


def fmt_hm(minutes: float) -> str:
    """Minutes as "5h 10m", "8h" or "45m"."""
    total = round(minutes)
    sign = "-" if total < 0 else ""
    hours, mins = divmod(abs(total), 60)
    if hours and mins:
        return f"{sign}{hours}h {mins}m"
    if hours:
        return f"{sign}{hours}h"
    return f"{sign}{mins}m"


def fmt_value(value: float, unit: str, field: str = "sum") -> str:
    """A metric value with its unit: minutes as h/m, everything else as a number + unit."""
    if field == "count":
        return fmt_num(value)
    if unit == "minutes":
        return fmt_hm(value)
    return fmt_num(value) + _UNIT_SUFFIX.get(unit, f" {unit}" if unit else "")


def fmt_pct(fraction: float) -> str:
    return f"{round(fraction * 100)}%"
