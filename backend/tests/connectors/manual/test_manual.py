import json
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
import time_machine

from statquest.connectors.manual import CONNECTOR
from statquest.contracts import ConnectorMode, ConnectorSettings, PayloadError, PushPayload


def payload(**fields: object) -> PushPayload:
    return PushPayload("application/json", {}, body=json.dumps(fields).encode())


@time_machine.travel("2026-03-19T10:00:00+00:00", tick=False)
async def test_manual_defaults_and_independent_submissions() -> None:
    connector = CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))
    assert connector.modes == {ConnectorMode.PUSH}
    assert connector.is_configured({})
    body = payload(kind="steps", value=7, note="Walk to the park")
    [first] = await connector.handle_push(body)
    [second] = await connector.handle_push(body)

    assert first.source == "manual"
    assert first.kind == "steps"
    assert first.unit == "count"
    assert first.value == 7
    assert first.attributes == {"note": "Walk to the park"}
    assert first.ts == datetime(2026, 3, 19, 11, tzinfo=ZoneInfo("Europe/Warsaw"))
    assert UUID(first.source_event_id).version == 4
    assert first.source_event_id != second.source_event_id


async def test_custom_unit_and_local_times() -> None:
    connector = CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))
    [event] = await connector.handle_push(
        payload(
            kind="custom.practice",
            value=10,
            unit="sets",
            ts="2026-07-01T10:00:00",
            end_ts="2026-07-01T11:00:00+02:00",
        )
    )
    assert event.unit == "sets"
    assert event.ts.isoformat() == "2026-07-01T10:00:00+02:00"
    assert event.end_ts is not None
    assert event.end_ts.isoformat() == "2026-07-01T11:00:00+02:00"


@pytest.mark.parametrize(
    ("timestamp", "offset"),
    [("2026-03-29T02:30:00", "+01:00"), ("2026-10-25T02:30:00", "+02:00")],
)
async def test_manual_local_timestamp_at_dst_transition(timestamp: str, offset: str) -> None:
    connector = CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))
    [event] = await connector.handle_push(payload(kind="mood", value=4, ts=timestamp))
    assert event.ts.isoformat() == timestamp + offset


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (payload(kind="steps", value=1, unit="private-value"), "requires unit 'count'"),
        (payload(kind="private-value", value=1), "unknown metric kind"),
        (payload(kind="custom.practice", value=1), "unit is required"),
        (payload(kind="steps", value=1, note="private-value" * 100), "note"),
        (payload(kind="steps", value=float("inf")), "value must be finite"),
        (PushPayload("application/json", {}, body=b"{wrong"), "JSON"),
        (PushPayload("application/json", {}), "body"),
    ],
)
async def test_invalid_manual_payload(body: PushPayload, message: str) -> None:
    with pytest.raises(PayloadError, match=message) as error:
        await CONNECTOR(ConnectorSettings({})).handle_push(body)
    assert "private-value" not in str(error.value)
