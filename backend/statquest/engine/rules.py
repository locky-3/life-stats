"""Rules YAML schema (CONTRACTS.md §7), safe loading and validation.

* YAML is parsed with a `yaml.SafeLoader` subclass that caps nesting depth, rejects duplicate
  keys and recursive aliases, and bounds the alias-expanded size (no "billion laughs").
* The structure is validated by pydantic models with `extra="forbid"`.
* Cross references (stat ids, streak ids, unique ids, reason placeholders) are checked afterwards.
* Every error is a human-readable string prefixed with its path, e.g.
  `stats[2].inputs[0].target: must be > 0`.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import ErrorDetails

from statquest.contracts import RulesValidationError, is_valid_kind

MAX_RULES_BYTES = 200_000
MAX_DEPTH = 24
MAX_NODES = 50_000
MIN_XP_PER = 1e-6
"""Smallest allowed `xp[].per` (keeps `value / per` meaningful)."""

AggField = Literal["sum", "avg", "min", "max", "count"]
Op = Literal["<", "<=", ">", ">=", "==", "!="]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
REASON_PLACEHOLDERS = frozenset({"value", "value_hm", "target", "target_hm", "metric"})
_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")


def _check_kind(v: str) -> str:
    if not is_valid_kind(v):
        raise ValueError(
            f"unknown metric kind {v!r} (see GET /api/v1/metric-kinds; custom kinds look like custom.pushups)"
        )
    return v


MetricKindStr = Annotated[str, AfterValidator(_check_kind)]
StatIdStr = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{1,15}$")]
Ident = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=80)]
Text = Annotated[str, Field(max_length=500)]
Icon = Annotated[str, Field(max_length=16)]


class _Model(BaseModel):
    # strict: no silent coercion ("10000" -> 10000.0, true -> 1); ints are still accepted as floats.
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


# --- conditions --------------------------------------------------------------


class Comparison(_Model):
    metric: MetricKindStr
    field: AggField = "sum"
    op: Op
    value: Finite
    offset_days: int = Field(default=0, ge=0, le=366)
    missing: bool = False


class AllOf(_Model):
    all: list[Condition] = Field(min_length=1, max_length=50)


class AnyOf(_Model):
    any: list[Condition] = Field(min_length=1, max_length=50)


class NotOf(_Model):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, populate_by_name=True)
    not_: Condition = Field(alias="not")


def _condition_tag(v: Any) -> str | None:
    if isinstance(v, dict):
        for key in ("all", "any", "not"):
            if key in v:
                return f"<{key}>"
        return "<comparison>"
    if isinstance(v, BaseModel):
        return {Comparison: "<comparison>", AllOf: "<all>", AnyOf: "<any>", NotOf: "<not>"}.get(type(v))
    return None


Condition = Annotated[
    Annotated[Comparison, Tag("<comparison>")]
    | Annotated[AllOf, Tag("<all>")]
    | Annotated[AnyOf, Tag("<any>")]
    | Annotated[NotOf, Tag("<not>")],
    Discriminator(
        _condition_tag,
        custom_error_type="condition_type",
        custom_error_message=(
            "must be a comparison {metric, op, value} or one of {all: [...]}, {any: [...]}, {not: ...}"
        ),
    ),
]

AllOf.model_rebuild()
AnyOf.model_rebuild()
NotOf.model_rebuild()


def iter_comparisons(cond: Condition) -> Iterator[Comparison]:
    """Depth-first, left-to-right comparisons of a condition tree."""
    if isinstance(cond, Comparison):
        yield cond
    elif isinstance(cond, AllOf):
        for c in cond.all:
            yield from iter_comparisons(c)
    elif isinstance(cond, AnyOf):
        for c in cond.any:
            yield from iter_comparisons(c)
    else:
        yield from iter_comparisons(cond.not_)


# --- sections ----------------------------------------------------------------


class Title(_Model):
    min_level: int = Field(default=1, ge=1, le=1000)
    top_stat: StatIdStr | None = None
    title: Name


class CharacterRules(_Model):
    name: Name = "Adventurer"
    titles: list[Title] = Field(default_factory=list, max_length=100)


class Leveling(_Model):
    base_xp: Finite = Field(default=100, gt=0, le=1_000_000)
    growth: Finite = Field(default=1.15, ge=1, le=10)
    stat_base_xp: Finite = Field(default=50, gt=0, le=1_000_000)
    stat_growth: Finite = Field(default=1.12, ge=1, le=10)


class StatInputRule(_Model):
    metric: MetricKindStr
    field: AggField = "sum"
    target: Finite = Field(gt=0)
    weight: Finite = Field(default=1.0, gt=0)
    direction: Literal["higher_is_better", "lower_is_better"] = "higher_is_better"
    missing: Literal["zero", "skip"] = "zero"


class StatRule(_Model):
    id: StatIdStr
    name: Name
    description: Text = ""
    icon: Icon | None = None
    color: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] | None = None
    window_days: int = Field(default=7, ge=1, le=365)
    inputs: list[StatInputRule] = Field(min_length=1, max_length=20)


class XpRule(_Model):
    id: Ident
    metric: MetricKindStr
    field: AggField = "sum"
    per: Finite = Field(ge=MIN_XP_PER, le=1e12)
    xp: int = Field(ge=1, le=1_000_000)
    stat: StatIdStr | None = None
    daily_cap: int | None = Field(default=None, ge=1, le=10_000_000)


class Effect(_Model):
    stat: StatIdStr
    multiplier: Finite = Field(gt=0, le=10)


class BuffRule(_Model):
    id: Ident
    name: Name
    kind: Literal["buff", "debuff"]
    icon: Icon | None = None
    description: Text = ""
    when: Condition
    effects: list[Effect] = Field(min_length=1, max_length=32)
    reason: Annotated[str, Field(max_length=200)] | None = None


class QuestRule(_Model):
    id: Ident
    title: Name
    description: Text = ""
    stat: StatIdStr | None = None
    metric: MetricKindStr
    field: AggField = "sum"
    op: Op = ">="
    target: Finite
    xp: int = Field(default=0, ge=0, le=1_000_000)
    weekdays: list[Weekday] = Field(default_factory=lambda: list(WEEKDAYS), min_length=1, max_length=7)


class StreakRule(_Model):
    id: Ident
    name: Name
    when: Condition


class TotalCriterion(_Model):
    metric: MetricKindStr
    field: AggField = "sum"
    gte: Finite = Field(gt=0)


class StreakCriterion(_Model):
    id: Ident
    gte: int = Field(ge=1)


class LevelCriterion(_Model):
    gte: int = Field(ge=1, le=1000)


class StatCriterion(_Model):
    id: StatIdStr
    gte: Finite = Field(gt=0, le=100)


class DaysCriterion(_Model):
    when: Condition
    gte: int = Field(ge=1)


CRITERION_KEYS = ("total", "streak", "level", "stat", "days")


class Criterion(_Model):
    total: TotalCriterion | None = None
    streak: StreakCriterion | None = None
    level: LevelCriterion | None = None
    stat: StatCriterion | None = None
    days: DaysCriterion | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Criterion:
        n = sum(getattr(self, k) is not None for k in CRITERION_KEYS)
        if n != 1:
            raise ValueError(f"needs exactly one of {', '.join(CRITERION_KEYS)} (got {n})")
        return self


class AchievementRule(_Model):
    id: Ident
    title: Name
    description: Text = ""
    icon: Icon | None = None
    xp: int = Field(default=0, ge=0, le=1_000_000)
    criterion: Criterion


class Rules(_Model):
    version: Literal[1]

    @field_validator("version", mode="before")
    @classmethod
    def _version_exact_int(cls, v: Any) -> Any:
        # `true == 1` and `1.0 == 1` in Python, so Literal[1] alone would accept `version: true`
        # or `version: 1.0`: the version must be the integer 1 itself.
        if isinstance(v, bool):
            raise ValueError(f"must be 1 (got {_short(v)})")
        if isinstance(v, float):
            raise ValueError(f"must be the whole number 1, without a decimal point (got {_short(v)})")
        return v

    character: CharacterRules = Field(default_factory=CharacterRules)
    leveling: Leveling = Field(default_factory=Leveling)
    stats: list[StatRule] = Field(min_length=1, max_length=32)
    xp: list[XpRule] = Field(default_factory=list, max_length=200)
    buffs: list[BuffRule] = Field(default_factory=list, max_length=200)
    quests: list[QuestRule] = Field(default_factory=list, max_length=200)
    streaks: list[StreakRule] = Field(default_factory=list, max_length=100)
    achievements: list[AchievementRule] = Field(default_factory=list, max_length=500)

    def stat(self, stat_id: str) -> StatRule:
        for s in self.stats:
            if s.id == stat_id:
                return s
        raise KeyError(stat_id)


_ALL_MODELS: tuple[type[BaseModel], ...] = (
    Comparison,
    AllOf,
    AnyOf,
    NotOf,
    Title,
    CharacterRules,
    Leveling,
    StatInputRule,
    StatRule,
    XpRule,
    Effect,
    BuffRule,
    QuestRule,
    StreakRule,
    TotalCriterion,
    StreakCriterion,
    LevelCriterion,
    StatCriterion,
    DaysCriterion,
    Criterion,
    AchievementRule,
    Rules,
)
_KNOWN_KEYS = sorted({(f.alias or name) for m in _ALL_MODELS for name, f in m.model_fields.items()})


# --- YAML loading ----------------------------------------------------------------


class _YamlLimitError(Exception):
    pass


class _LimitedLoader(yaml.SafeLoader):
    """SafeLoader that refuses absurd nesting while composing (before any recursion blows up),
    keeps dates as plain strings and turns constructor crashes into readable errors."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self._depth = 0

    def compose_node(self, parent: Any, index: Any) -> Any:
        self._depth += 1
        try:
            if self._depth > MAX_DEPTH:
                mark = self.peek_event().start_mark  # type: ignore[no-untyped-call]
                raise _YamlLimitError(f"line {mark.line + 1}: nested deeper than {MAX_DEPTH} levels")
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def construct_object(self, node: yaml.Node, deep: bool = False) -> Any:
        try:
            return super().construct_object(node, deep)
        except (yaml.YAMLError, _YamlLimitError, RecursionError):
            raise
        except Exception as exc:  # e.g. `!!int nope`, `!!float x`, `!!binary ...` -> ValueError/TypeError
            shown = node.value if isinstance(node, yaml.ScalarNode) else node.tag
            raise _YamlLimitError(
                f"line {node.start_mark.line + 1}: cannot read {_short(shown)} as {_tag_name(node.tag)}"
                f" ({type(exc).__name__})"
            ) from None


def _construct_timestamp_as_text(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    # Rules never need dates; unquoted `2026-02-30` would otherwise crash the date constructor.
    return loader.construct_scalar(node)  # type: ignore[arg-type]


_LimitedLoader.add_constructor("tag:yaml.org,2002:timestamp", _construct_timestamp_as_text)


def _tag_name(tag: str) -> str:
    return tag.rsplit(":", 1)[-1] if tag.startswith("tag:yaml.org,2002:") else tag


def _check_graph(root: yaml.Node) -> None:
    """Reject recursive aliases, duplicate keys and alias-expanded documents that are too big/deep."""
    memo: dict[int, tuple[int, int]] = {}  # id(node) -> (expanded size, height)
    visiting: set[int] = set()

    def walk(node: yaml.Node, depth: int) -> tuple[int, int]:
        key = id(node)
        if key in visiting:
            raise _YamlLimitError(f"line {node.start_mark.line + 1}: recursive alias")
        if key in memo:
            size, height = memo[key]
            # `height` counts this node itself, which sits at `depth`.
            if depth + height - 1 > MAX_DEPTH:
                raise _YamlLimitError(
                    f"line {node.start_mark.line + 1}: nested deeper than {MAX_DEPTH} levels"
                )
            return size, height
        if depth > MAX_DEPTH:
            raise _YamlLimitError(f"line {node.start_mark.line + 1}: nested deeper than {MAX_DEPTH} levels")
        visiting.add(key)
        size, height = 1, 1
        children: list[yaml.Node] = []
        if isinstance(node, yaml.SequenceNode):
            children = list(node.value)
        elif isinstance(node, yaml.MappingNode):
            seen: dict[str, int] = {}
            merge_line: int | None = None
            for k, v in node.value:
                if isinstance(k, yaml.ScalarNode) and k.tag == "tag:yaml.org,2002:merge":
                    if merge_line is not None:
                        raise _YamlLimitError(
                            f"line {k.start_mark.line + 1}: duplicate merge key '<<' "
                            f"(first defined on line {merge_line}; use `<<: [*a, *b]` to merge several)"
                        )
                    merge_line = k.start_mark.line + 1
                elif isinstance(k, yaml.ScalarNode):
                    if k.value in seen:
                        raise _YamlLimitError(
                            f"line {k.start_mark.line + 1}: duplicate key {k.value!r} "
                            f"(first defined on line {seen[k.value]})"
                        )
                    seen[k.value] = k.start_mark.line + 1
                children.extend((k, v))
        for child in children:
            csize, cheight = walk(child, depth + 1)
            size += csize
            height = max(height, cheight + 1)
            if size > MAX_NODES:
                raise _YamlLimitError(f"document expands to more than {MAX_NODES} nodes (alias bomb?)")
        visiting.discard(key)
        memo[key] = (size, height)
        return size, height

    walk(root, 1)


def load_yaml(text: str) -> Any:
    """Parse YAML safely. Raises RulesValidationError with readable messages."""
    if len(text.encode("utf-8", "surrogatepass")) > MAX_RULES_BYTES:
        raise RulesValidationError([f"rules: file is larger than {MAX_RULES_BYTES // 1000} KB"])
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        line = text.count("\n", 0, exc.start) + 1
        raise RulesValidationError([f"yaml: line {line}: invalid character (unpaired surrogate)"]) from None
    loader = _LimitedLoader(text)
    try:
        node = loader.get_single_node()
        if node is None:
            raise RulesValidationError(["rules: file is empty"])
        _check_graph(node)
        return loader.construct_document(node)
    except _YamlLimitError as exc:
        raise RulesValidationError([f"yaml: {exc}"]) from None
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        where = f"line {mark.line + 1}, column {mark.column + 1}: " if mark else ""
        problem = exc.problem or exc.context or "invalid YAML"
        raise RulesValidationError([f"yaml: {where}{problem}"]) from None
    except yaml.YAMLError as exc:
        raise RulesValidationError([f"yaml: {exc}"]) from None
    except RecursionError:
        raise RulesValidationError([f"yaml: nested deeper than {MAX_DEPTH} levels"]) from None
    except RulesValidationError:
        raise
    except Exception as exc:  # defensive: validation must report, never crash
        raise RulesValidationError([f"yaml: could not read the file ({type(exc).__name__})"]) from None
    finally:
        loader.dispose()


# --- error formatting -----------------------------------------------------------------


def format_loc(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        elif part.startswith("<"):  # discriminator tags of Condition
            continue
        else:
            out += ("." if out else "") + part
    return out or "rules"


def _num(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def _format_error(err: ErrorDetails) -> str:
    t = err["type"]
    ctx: dict[str, Any] = dict(err.get("ctx") or {})
    loc = err["loc"]
    got = err.get("input")
    if t == "missing":
        msg = "required"
    elif t == "extra_forbidden":
        key = str(loc[-1]) if loc else ""
        hint = difflib.get_close_matches(key, _KNOWN_KEYS, n=1)
        msg = "unknown key" + (f" (did you mean {hint[0]!r}?)" if hint else "")
    elif t == "greater_than":
        msg = f"must be > {_num(ctx['gt'])}"
    elif t == "greater_than_equal":
        msg = f"must be >= {_num(ctx['ge'])}"
    elif t == "less_than":
        msg = f"must be < {_num(ctx['lt'])}"
    elif t == "less_than_equal":
        msg = f"must be <= {_num(ctx['le'])}"
    elif t == "too_short":
        msg = f"must have at least {ctx.get('min_length')} item(s)"
    elif t == "too_long":
        msg = f"must have at most {ctx.get('max_length')} item(s)"
    elif t == "string_too_short":
        msg = "must not be empty"
    elif t == "string_too_long":
        msg = f"must be at most {ctx.get('max_length')} characters"
    elif t == "string_pattern_mismatch":
        msg = f"must match {ctx.get('pattern')} (got {_short(got)})"
    elif t == "literal_error":
        msg = f"must be one of {ctx.get('expected')} (got {_short(got)})"
    elif t == "finite_number":
        msg = "must be a finite number"
    elif t == "float_type":
        msg = f"must be a number (got {_short(got)})"
    elif t in ("int_type", "int_from_float"):
        msg = f"must be a whole number (got {_short(got)})"
    elif t == "bool_type":
        msg = f"must be true or false (got {_short(got)})"
    elif t == "string_type":
        msg = f"must be text; put it in quotes (got {_short(got)})"
    elif t == "value_error":
        msg = str(ctx.get("error", err["msg"]))
    elif t == "model_type" or t == "dict_type":
        msg = f"must be a mapping (key: value pairs), got {_short(got)}"
    elif t == "list_type":
        msg = f"must be a list, got {_short(got)}"
    else:
        msg = err["msg"].replace("Input should be", "must be")
    return f"{format_loc(loc)}: {msg}"


# --- cross references ------------------------------------------------------------------


def _cross_check(rules: Rules) -> list[str]:
    errors: list[str] = []
    stat_ids = {s.id for s in rules.stats}
    streak_ids = {s.id for s in rules.streaks}

    def unique(section: str, ids: list[str]) -> None:
        first: dict[str, int] = {}
        for i, v in enumerate(ids):
            if v in first:
                errors.append(f"{section}[{i}].id: duplicate id {v!r} (also used by {section}[{first[v]}])")
            else:
                first[v] = i

    unique("stats", [s.id for s in rules.stats])
    unique("xp", [x.id for x in rules.xp])
    unique("buffs", [b.id for b in rules.buffs])
    unique("quests", [q.id for q in rules.quests])
    unique("streaks", [s.id for s in rules.streaks])
    unique("achievements", [a.id for a in rules.achievements])

    known = ", ".join(sorted(stat_ids))

    def stat_ref(path: str, sid: str | None) -> None:
        if sid is not None and sid not in stat_ids:
            errors.append(f"{path}: unknown stat {sid!r} (defined stats: {known})")

    for i, t in enumerate(rules.character.titles):
        stat_ref(f"character.titles[{i}].top_stat", t.top_stat)
    for i, x in enumerate(rules.xp):
        stat_ref(f"xp[{i}].stat", x.stat)
    for i, b in enumerate(rules.buffs):
        seen: set[str] = set()
        for j, e in enumerate(b.effects):
            stat_ref(f"buffs[{i}].effects[{j}].stat", e.stat)
            if e.stat in seen:
                errors.append(f"buffs[{i}].effects[{j}].stat: stat {e.stat!r} listed twice")
            seen.add(e.stat)
        if b.reason is not None:
            for name in _PLACEHOLDER_RE.findall(b.reason):
                if name not in REASON_PLACEHOLDERS:
                    allowed = ", ".join("{" + p + "}" for p in sorted(REASON_PLACEHOLDERS))
                    errors.append(f"buffs[{i}].reason: unknown placeholder {{{name}}} (allowed: {allowed})")
    for i, q in enumerate(rules.quests):
        stat_ref(f"quests[{i}].stat", q.stat)
        if len(set(q.weekdays)) != len(q.weekdays):
            errors.append(f"quests[{i}].weekdays: contains duplicates")
    for i, a in enumerate(rules.achievements):
        c = a.criterion
        if c.stat is not None:
            stat_ref(f"achievements[{i}].criterion.stat.id", c.stat.id)
        if c.streak is not None and c.streak.id not in streak_ids:
            known_streaks = ", ".join(sorted(streak_ids)) or "none"
            errors.append(
                f"achievements[{i}].criterion.streak.id: unknown streak {c.streak.id!r} "
                f"(defined streaks: {known_streaks})"
            )
    return errors


# --- public API -------------------------------------------------------------------


def parse_rules(text: str) -> Rules:
    """Parse and fully validate rules YAML. Raises RulesValidationError, and nothing else."""
    try:
        return _parse_rules(text)
    except RulesValidationError:
        raise
    except Exception as exc:  # defensive: any crash becomes a validation error, never a 500
        raise RulesValidationError([f"rules: could not be validated ({type(exc).__name__})"]) from None


def _parse_rules(text: str) -> Rules:
    if not isinstance(text, str):
        raise RulesValidationError(["rules: must be text"])
    data = load_yaml(text)
    if not isinstance(data, dict):
        raise RulesValidationError(["rules: top level must be a mapping (key: value pairs)"])
    try:
        rules = Rules.model_validate(data)
    except ValidationError as exc:
        raise RulesValidationError([_format_error(e) for e in exc.errors()]) from None
    errors = _cross_check(rules)
    if errors:
        raise RulesValidationError(errors)
    return rules


def validate_rules_text(text: str) -> list[str]:
    """Human-readable errors; an empty list means the rules are valid."""
    try:
        parse_rules(text)
    except RulesValidationError as exc:
        return exc.errors
    return []


def load_rules_file(path: Path) -> Rules:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise RulesValidationError([f"rules: file not found: {path}"]) from None
    except UnicodeDecodeError:
        raise RulesValidationError(["rules: file is not valid UTF-8"]) from None
    return parse_rules(text)
