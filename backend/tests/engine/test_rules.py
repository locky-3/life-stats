"""Rules validation: the default file, invalid structures, cross references and YAML safety."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from statquest.contracts import RulesValidationError
from statquest.engine.rules import (
    MAX_DEPTH,
    MAX_RULES_BYTES,
    AllOf,
    Comparison,
    NotOf,
    iter_comparisons,
    load_rules_file,
    parse_rules,
    validate_rules_text,
)
from tests.engine.conftest import DEFAULT_RULES_PATH, rules_dict

# --- the shipped defaults ------------------------------------------------------


def test_default_rules_file_is_valid(default_rules_text: str) -> None:
    assert validate_rules_text(default_rules_text) == []
    rules = load_rules_file(DEFAULT_RULES_PATH)
    assert [s.id for s in rules.stats] == ["STR", "VIT", "INT", "FOCUS", "ENV"]
    assert len(rules.xp) >= 8
    assert len(rules.buffs) >= 6
    assert len(rules.quests) >= 8
    assert len(rules.streaks) >= 4
    assert len(rules.achievements) >= 12
    buff_ids = {b.id for b in rules.buffs}
    assert {"sleep_deprived", "well_rested", "stuffy_air", "in_the_zone", "couch_potato"} <= buff_ids
    assert {b.kind for b in rules.buffs} == {"buff", "debuff"}
    # ENV's co2 input follows the contract: avg, lower is better, skipped when missing.
    co2 = rules.stat("ENV").inputs[0]
    assert (co2.metric, co2.field, co2.direction, co2.missing) == ("co2", "avg", "lower_is_better", "skip")
    # A catch-all title exists, so every level has a title.
    assert rules.character.titles[-1].min_level == 1
    assert rules.character.titles[-1].top_stat is None


def test_default_sleep_deprived_matches_contract() -> None:
    rules = load_rules_file(DEFAULT_RULES_PATH)
    b = next(b for b in rules.buffs if b.id == "sleep_deprived")
    assert b.kind == "debuff"
    assert b.when == Comparison(metric="sleep", op="<", value=360)
    assert {e.stat: e.multiplier for e in b.effects}["INT"] == 0.8


def test_minimal_rules_get_defaults() -> None:
    rules = parse_rules(yaml.safe_dump(rules_dict()))
    assert rules.leveling.base_xp == 100
    assert rules.xp == [] and rules.buffs == [] and rules.achievements == []
    inp = rules.stats[0].inputs[0]
    assert (inp.field, inp.direction, inp.missing) == ("sum", "higher_is_better", "zero")


def test_condition_forms_parse() -> None:
    cond = {
        "all": [
            {"metric": "steps", "op": "<", "value": 3000, "offset_days": 1},
            {"not": {"metric": "workout", "op": ">", "value": 0}},
            {"any": [{"metric": "mood", "field": "avg", "op": ">=", "value": 4, "missing": True}]},
        ]
    }
    buffs = [
        {
            "id": "b",
            "name": "B",
            "kind": "buff",
            "when": cond,
            "effects": [{"stat": "STR", "multiplier": 1.1}],
        }
    ]
    rules = parse_rules(yaml.safe_dump(rules_dict(buffs=buffs)))
    when = rules.buffs[0].when
    assert isinstance(when, AllOf)
    assert isinstance(when.all[1], NotOf)
    assert [c.metric for c in iter_comparisons(when)] == ["steps", "workout", "mood"]


def test_custom_kinds_and_yaml_anchors_are_allowed() -> None:
    text = """
version: 1
stats:
  - id: STR
    name: Strength
    inputs:
      - &pushups {metric: custom.pushups, target: 50}
  - id: VIT
    name: Vitality
    inputs:
      - *pushups
"""
    rules = parse_rules(text)
    assert rules.stats[1].inputs[0].metric == "custom.pushups"


# --- invalid structures --------------------------------------------------------------

Mutator = Callable[[dict[str, Any]], None]


def _set(path: str, value: Any) -> Mutator:
    def mutate(d: dict[str, Any]) -> None:
        cur: Any = d
        parts = path.split(".")
        for p in parts[:-1]:
            cur = cur[int(p)] if p.isdigit() else cur[p]
        last = parts[-1]
        if last.isdigit():
            cur[int(last)] = value
        else:
            cur[last] = value

    return mutate


def _del(path: str) -> Mutator:
    def mutate(d: dict[str, Any]) -> None:
        cur: Any = d
        parts = path.split(".")
        for p in parts[:-1]:
            cur = cur[int(p)] if p.isdigit() else cur[p]
        del cur[parts[-1]]

    return mutate


BUFF = {
    "id": "tired",
    "name": "Tired",
    "kind": "debuff",
    "when": {"metric": "sleep", "op": "<", "value": 360},
    "effects": [{"stat": "STR", "multiplier": 0.8}],
}
QUEST = {"id": "walk", "title": "Walk", "metric": "steps", "op": ">=", "target": 8000, "xp": 10}
STREAK = {"id": "walker", "name": "Walker", "when": {"metric": "steps", "op": ">=", "value": 8000}}
ACH = {"id": "first", "title": "First", "criterion": {"total": {"metric": "steps", "gte": 1}}}
XP = {"id": "steps_xp", "metric": "steps", "per": 1000, "xp": 5}


def _full() -> dict[str, Any]:
    return rules_dict(
        xp=[copy.deepcopy(XP)],
        buffs=[copy.deepcopy(BUFF)],
        quests=[copy.deepcopy(QUEST)],
        streaks=[copy.deepcopy(STREAK)],
        achievements=[copy.deepcopy(ACH)],
    )


def test_full_fixture_is_valid() -> None:
    assert validate_rules_text(yaml.safe_dump(_full())) == []


INVALID: list[tuple[str, Mutator, str]] = [
    ("unknown top-level key", _set("extra", 1), "extra: unknown key"),
    (
        "typo suggests a key",
        _set("stats.0.inputs.0.wieght", 1),
        "stats[0].inputs[0].wieght: unknown key (did you mean 'weight'?)",
    ),
    ("version", _set("version", 2), "version: must be one of 1"),
    ("missing stats", _del("stats"), "stats: required"),
    ("empty stats", _set("stats", []), "stats: must have at least 1 item(s)"),
    ("target zero", _set("stats.0.inputs.0.target", 0), "stats[0].inputs[0].target: must be > 0"),
    ("negative weight", _set("stats.0.inputs.0.weight", -1), "stats[0].inputs[0].weight: must be > 0"),
    ("bad stat id", _set("stats.0.id", "str"), "stats[0].id: must match"),
    (
        "unknown metric",
        _set("stats.0.inputs.0.metric", "stepz"),
        "stats[0].inputs[0].metric: unknown metric kind 'stepz'",
    ),
    ("bad field", _set("stats.0.inputs.0.field", "median"), "stats[0].inputs[0].field: must be one of"),
    (
        "bad direction",
        _set("stats.0.inputs.0.direction", "up"),
        "stats[0].inputs[0].direction: must be one of",
    ),
    ("bad missing", _set("stats.0.inputs.0.missing", "drop"), "stats[0].inputs[0].missing: must be one of"),
    ("window zero", _set("stats.0.window_days", 0), "stats[0].window_days: must be >= 1"),
    ("bad color", _set("stats.0.color", "red"), "stats[0].color: must match"),
    ("no inputs", _set("stats.0.inputs", []), "stats[0].inputs: must have at least 1 item(s)"),
    ("empty name", _set("stats.0.name", ""), "stats[0].name: must not be empty"),
    (
        "infinite target",
        _set("stats.0.inputs.0.target", float("inf")),
        "stats[0].inputs[0].target: must be a finite number",
    ),
    ("growth < 1", _set("leveling.growth", 0.5), "leveling.growth: must be >= 1"),
    ("base_xp zero", _set("leveling.base_xp", 0), "leveling.base_xp: must be > 0"),
    (
        "title top_stat unknown",
        _set("character.titles.0.top_stat", "LUCK"),
        "character.titles[0].top_stat: unknown stat 'LUCK'",
    ),
    ("xp per zero", _set("xp.0.per", 0), "xp[0].per: must be > 0"),
    ("xp stat unknown", _set("xp.0.stat", "NOPE"), "xp[0].stat: unknown stat 'NOPE' (defined stats: STR)"),
    ("xp bad id", _set("xp.0.id", "Steps XP"), "xp[0].id: must match"),
    ("xp cap zero", _set("xp.0.daily_cap", 0), "xp[0].daily_cap: must be >= 1"),
    ("buff bad kind", _set("buffs.0.kind", "curse"), "buffs[0].kind: must be one of"),
    ("buff bad op", _set("buffs.0.when.op", "=<"), "buffs[0].when.op: must be one of"),
    (
        "buff unknown metric",
        _set("buffs.0.when.metric", "naps"),
        "buffs[0].when.metric: unknown metric kind 'naps'",
    ),
    (
        "nested condition path",
        _set(
            "buffs.0.when",
            {"all": [{"metric": "sleep", "op": "<", "value": 1}, {"metric": "x", "op": "<", "value": 1}]},
        ),
        "buffs[0].when.all[1].metric: unknown metric kind 'x'",
    ),
    (
        "not missing value",
        _set("buffs.0.when", {"not": {"metric": "sleep", "op": "<"}}),
        "buffs[0].when.not.value: required",
    ),
    ("condition not a mapping", _set("buffs.0.when", 5), "buffs[0].when: must be a comparison"),
    ("empty all", _set("buffs.0.when", {"all": []}), "buffs[0].when.all: must have at least 1 item(s)"),
    ("negative offset", _set("buffs.0.when.offset_days", -1), "buffs[0].when.offset_days: must be >= 0"),
    (
        "effect stat unknown",
        _set("buffs.0.effects.0.stat", "INT"),
        "buffs[0].effects[0].stat: unknown stat 'INT'",
    ),
    (
        "multiplier zero",
        _set("buffs.0.effects.0.multiplier", 0),
        "buffs[0].effects[0].multiplier: must be > 0",
    ),
    (
        "duplicate effect stat",
        _set("buffs.0.effects", [{"stat": "STR", "multiplier": 0.8}, {"stat": "STR", "multiplier": 0.9}]),
        "buffs[0].effects[1].stat: stat 'STR' listed twice",
    ),
    ("no effects", _set("buffs.0.effects", []), "buffs[0].effects: must have at least 1 item(s)"),
    (
        "bad placeholder",
        _set("buffs.0.reason", "Slept {hours}"),
        "buffs[0].reason: unknown placeholder {hours}",
    ),
    (
        "format attack placeholder",
        _set("buffs.0.reason", "{value.__class__}"),
        "buffs[0].reason: unknown placeholder",
    ),
    ("quest weekday", _set("quests.0.weekdays", ["monday"]), "quests[0].weekdays[0]: must be one of"),
    (
        "quest duplicate weekday",
        _set("quests.0.weekdays", ["mon", "mon"]),
        "quests[0].weekdays: contains duplicates",
    ),
    ("quest stat unknown", _set("quests.0.stat", "ZZ"), "quests[0].stat: unknown stat 'ZZ'"),
    ("quest negative xp", _set("quests.0.xp", -5), "quests[0].xp: must be >= 0"),
    ("quest missing target", _del("quests.0.target"), "quests[0].target: required"),
    ("streak bad condition", _set("streaks.0.when", {"metric": "steps"}), "streaks[0].when.op: required"),
    (
        "achievement unknown streak",
        _set("achievements.0.criterion", {"streak": {"id": "nope", "gte": 3}}),
        "achievements[0].criterion.streak.id: unknown streak 'nope' (defined streaks: walker)",
    ),
    (
        "achievement unknown stat",
        _set("achievements.0.criterion", {"stat": {"id": "INT", "gte": 50}}),
        "achievements[0].criterion.stat.id: unknown stat 'INT'",
    ),
    (
        "achievement two criteria",
        _set("achievements.0.criterion", {"level": {"gte": 2}, "total": {"metric": "steps", "gte": 1}}),
        "achievements[0].criterion: needs exactly one of total, streak, level, stat, days (got 2)",
    ),
    (
        "achievement no criterion",
        _set("achievements.0.criterion", {}),
        "achievements[0].criterion: needs exactly one",
    ),
    (
        "achievement stat > 100",
        _set("achievements.0.criterion", {"stat": {"id": "STR", "gte": 101}}),
        "achievements[0].criterion.stat.gte: must be <= 100",
    ),
    (
        "achievement total zero",
        _set("achievements.0.criterion.total.gte", 0),
        "achievements[0].criterion.total.gte: must be > 0",
    ),
    (
        "achievement days condition",
        _set(
            "achievements.0.criterion",
            {"days": {"when": {"metric": "steps", "op": "~", "value": 1}, "gte": 3}},
        ),
        "achievements[0].criterion.days.when.op: must be one of",
    ),
    ("list instead of mapping", _set("leveling", [1, 2]), "leveling: must be a mapping"),
    ("mapping instead of list", _set("xp", {"id": "a"}), "xp: must be a list"),
]


@pytest.mark.parametrize(
    ("mutate", "expected"), [(m, e) for _, m, e in INVALID], ids=[n for n, _, _ in INVALID]
)
def test_invalid_rules_report_path_prefixed_errors(mutate: Mutator, expected: str) -> None:
    d = _full()
    mutate(d)
    errors = validate_rules_text(yaml.safe_dump(d, sort_keys=False))
    assert errors, "expected validation errors"
    assert any(e.startswith(expected) or expected in e for e in errors), errors


@pytest.mark.parametrize("section", ["stats", "xp", "buffs", "quests", "streaks", "achievements"])
def test_duplicate_ids_are_rejected(section: str) -> None:
    d = _full()
    d[section].append(copy.deepcopy(d[section][0]))
    errors = validate_rules_text(yaml.safe_dump(d))
    first_id = d[section][0]["id"]
    assert f"{section}[1].id: duplicate id {first_id!r} (also used by {section}[0])" in errors


def test_multiple_errors_are_all_reported() -> None:
    d = _full()
    d["stats"][0]["inputs"][0]["target"] = -1
    d["quests"][0]["xp"] = -1
    errors = validate_rules_text(yaml.safe_dump(d))
    assert len(errors) == 2


def test_parse_rules_raises_rules_validation_error() -> None:
    with pytest.raises(RulesValidationError) as exc:
        parse_rules("version: 1\nstats: []\n")
    assert exc.value.errors == ["stats: must have at least 1 item(s)"]


# --- YAML safety ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "rules: file is empty"),
        ("# only a comment\n", "rules: file is empty"),
        ("- 1\n- 2\n", "rules: top level must be a mapping"),
        ("version: [1\n", "yaml: line 2, column 1"),
        ("version: 1\nversion: 1\n", "yaml: line 2: duplicate key 'version' (first defined on line 1)"),
        ("a: &a [*a]\n", "yaml: line 1: recursive alias"),
        (
            "[" * (MAX_DEPTH + 5) + "]" * (MAX_DEPTH + 5),
            f"yaml: line 1: nested deeper than {MAX_DEPTH} levels",
        ),
        ("[" * 5000 + "]" * 5000, f"yaml: line 1: nested deeper than {MAX_DEPTH} levels"),
        ("x: !!python/object/apply:os.system ['echo pwned']\n", "yaml: "),
        ("x: !!python/name:os.system\n", "yaml: "),
    ],
)
def test_unsafe_or_broken_yaml_is_rejected(text: str, expected: str) -> None:
    errors = validate_rules_text(text)
    assert len(errors) == 1
    assert errors[0].startswith(expected), errors


def test_billion_laughs_is_rejected() -> None:
    lines = ['a: &a ["lol", "lol", "lol", "lol", "lol", "lol", "lol", "lol", "lol", "lol"]']
    for i in range(1, 9):
        prev, cur = chr(ord("a") + i - 1), chr(ord("a") + i)
        lines.append(f"{cur}: &{cur} [" + ", ".join([f"*{prev}"] * 10) + "]")
    errors = validate_rules_text("\n".join(lines))
    assert errors == ["yaml: document expands to more than 50000 nodes (alias bomb?)"]


def test_alias_depth_is_counted_after_expansion() -> None:
    nested = "[" * 15 + "1" + "]" * 15
    text = f"a: &a {nested}\nb: {'[' * 15}*a{']' * 15}\n"
    assert validate_rules_text(text) == [f"yaml: line 1: nested deeper than {MAX_DEPTH} levels"]


def test_oversized_text_is_rejected() -> None:
    text = "version: 1\n" + "#" * MAX_RULES_BYTES
    assert validate_rules_text(text) == [f"rules: file is larger than {MAX_RULES_BYTES // 1000} KB"]


def test_load_rules_file_errors(tmp_path: Path) -> None:
    with pytest.raises(RulesValidationError, match="file not found"):
        load_rules_file(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(RulesValidationError, match="not valid UTF-8"):
        load_rules_file(bad)
