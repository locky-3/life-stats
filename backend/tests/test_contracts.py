"""Contract tests (owned by the orchestrator). They pin the shared interfaces."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from statquest.api import schemas
from statquest.contracts import (
    METRIC_KINDS,
    ConfigField,
    Connector,
    ConnectorMode,
    Database,
    Event,
    SimpleDatabase,
    day_anchor_for,
    is_valid_kind,
)

NOW = datetime(2026, 1, 1, 8, 0, tzinfo=UTC)


def _event(**kw: object) -> Event:
    base: dict[str, object] = {
        "source": "mock",
        "source_event_id": "1",
        "kind": "steps",
        "ts": NOW,
        "value": 100,
        "unit": "count",
    }
    base.update(kw)
    return Event.model_validate(base)


def test_valid_event() -> None:
    e = _event(attributes={"repo": "x"})
    assert e.value == 100.0


@pytest.mark.parametrize(
    "kw",
    [
        {"kind": "nope"},
        {"unit": "minutes"},  # wrong unit for steps
        {"ts": datetime(2026, 1, 1)},  # naive
        {"end_ts": NOW - timedelta(hours=1)},
        {"value": float("nan")},
        {"source": "Bad-Id"},
        {"extra": 1},
    ],
)
def test_invalid_events(kw: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _event(**kw)


def test_custom_kinds() -> None:
    assert is_valid_kind("custom.pushups")
    assert not is_valid_kind("custom.")
    assert not is_valid_kind("custom.Bad")
    assert _event(kind="custom.pushups", unit="reps").unit == "reps"


def test_sleep_anchored_to_end() -> None:
    assert day_anchor_for("sleep") == "end"
    assert day_anchor_for("steps") == "start"
    assert day_anchor_for("custom.x") == "start"
    assert all(k.id == key for key, k in METRIC_KINDS.items())


def test_config_field_env_var() -> None:
    assert ConfigField("token", "x", secret=True).env_var("github") == "STATQUEST_GITHUB_TOKEN"


def test_connector_is_configured() -> None:
    class Dummy(Connector):
        id = "dummy"
        display_name = "Dummy"
        description = ""
        modes = frozenset({ConnectorMode.PULL})
        config_fields = (ConfigField("key", "k"), ConfigField("opt", "o", required=False))

    assert not Dummy.is_configured({})
    assert Dummy.is_configured({"STATQUEST_DUMMY_KEY": "x"})


def test_schema_applies_and_upserts(db: SimpleDatabase) -> None:
    assert isinstance(db, Database)
    with db.connect() as con:
        tables = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
        assert {"raw_events", "connector_state", "sync_runs"} <= tables
        sql = (
            "insert into raw_events (source, source_event_id, kind, ts, value, unit) "
            "values (?, ?, ?, ?, ?, ?) on conflict do update set value = excluded.value"
        )
        con.execute(sql, ["mock", "1", "steps", NOW, 1.0, "count"])
        con.execute(sql, ["mock", "1", "steps", NOW, 2.0, "count"])
        assert con.execute("select count(*), max(value) from raw_events").fetchone() == (1, 2.0)
    db.init_schema()  # idempotent


def test_api_schemas_importable() -> None:
    assert "stats" in schemas.Character.model_fields
    assert "is_set" in schemas.ConfigFieldInfo.model_fields
