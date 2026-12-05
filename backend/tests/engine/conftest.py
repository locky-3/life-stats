"""Fixtures and helpers for engine tests."""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from statquest.contracts import SimpleDatabase
from statquest.engine.evaluator import MetricDay
from statquest.engine.rules import Rules, parse_rules

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RULES_PATH = REPO_ROOT / "config" / "rules.yaml"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: slower integration/performance test (still runs by default)")


BASE_RULES: dict[str, Any] = {
    "version": 1,
    "character": {"name": "Tester", "titles": [{"min_level": 1, "title": "Novice"}]},
    "leveling": {"base_xp": 100, "growth": 1.15, "stat_base_xp": 50, "stat_growth": 1.12},
    "stats": [
        {
            "id": "STR",
            "name": "Strength",
            "window_days": 1,
            "inputs": [{"metric": "steps", "target": 10000, "weight": 1}],
        }
    ],
}


def rules_dict(**sections: Any) -> dict[str, Any]:
    d = copy.deepcopy(BASE_RULES)
    d.update(copy.deepcopy(sections))
    return d


def make_rules(**sections: Any) -> Rules:
    """Rules from BASE_RULES with whole top-level sections replaced, validated like a real file."""
    return parse_rules(yaml.safe_dump(rules_dict(**sections), sort_keys=False))


def md(value: float, count: int = 1, unit: str = "") -> MetricDay:
    """A daily metric row where every event had the same value."""
    return MetricDay(
        sum=value, avg=value / count, min=value / count, max=value / count, count=count, unit=unit
    )


def insert_events(db: SimpleDatabase, rows: list[tuple[Any, ...]]) -> None:
    """rows: (source_event_id, kind, ts, end_ts, value, unit)."""
    with db.connect() as con:
        con.executemany(
            "INSERT INTO raw_events (source, source_event_id, kind, ts, end_ts, value, unit) "
            "VALUES ('test', ?, ?, ?, ?, ?, ?)",
            rows,
        )


@pytest.fixture
def default_rules_text() -> str:
    return DEFAULT_RULES_PATH.read_text(encoding="utf-8")


@pytest.fixture
def rules_file(tmp_path: Path, default_rules_text: str) -> Path:
    p = tmp_path / "rules.yaml"
    p.write_text(default_rules_text, encoding="utf-8")
    return p


def fixed_clock(d: date) -> Callable[[], date]:
    return lambda: d


def utc(s: str) -> datetime:
    return datetime.fromisoformat(s)
