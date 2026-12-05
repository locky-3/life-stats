import hashlib
import json

import pytest
import time_machine

from statquest.connectors.webhook import CONNECTOR
from statquest.contracts import ConnectorMode, ConnectorSettings, PayloadError, PushPayload


def payload(data: object) -> PushPayload:
    return PushPayload("application/json", {}, body=json.dumps(data).encode())


async def test_webhook_batches_with_explicit_ids_and_local_times() -> None:
    connector = CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))
    assert connector.modes == {ConnectorMode.PUSH}
    assert connector.is_configured({})
    event1, event2 = await connector.handle_push(
        payload(
            {
                "events": [
                    {
                        "id": "bed-1",
                        "kind": "sleep",
                        "value": 480,
                        "ts": "2026-07-01T22:00:00",
                        "end_ts": "2026-07-02T06:00:00",
                        "attributes": {"device": "clock"},
                    },
                    {"id": "sets-1", "kind": "custom.lifts", "value": 3, "unit": "sets"},
                ]
            }
        )
    )
    assert event1.source == "webhook"
    assert event1.source_event_id == "bed-1"
    assert event1.ts.isoformat() == "2026-07-01T22:00:00+02:00"
    assert event1.end_ts is not None
    assert event1.end_ts.isoformat() == "2026-07-02T06:00:00+02:00"
    assert event1.unit == "minutes"
    assert event1.attributes == {"device": "clock"}
    assert event2.unit == "sets"


async def test_webhook_hashes_canonical_input_with_effective_timestamp() -> None:
    connector = CONNECTOR(ConnectorSettings({}))
    with time_machine.travel("2026-01-01T10:00:00Z", tick=False):
        [first] = await connector.handle_push(
            payload({"value": 12, "attributes": {"z": 1, "a": True}, "kind": "steps"})
        )
    canonical = b'{"attributes":{"a":true,"z":1},"kind":"steps","ts":"2026-01-01T10:00:00+00:00","value":12}'
    with time_machine.travel("2026-01-01T11:00:00Z", tick=False):
        [second] = await connector.handle_push(
            payload(
                {"kind": "steps", "attributes": {"a": True, "z": 1}, "value": 12, "ts": first.ts.isoformat()}
            )
        )
    assert first.source_event_id == second.source_event_id == hashlib.sha256(canonical).hexdigest()
    assert first.ts.isoformat() == "2026-01-01T10:00:00+00:00"


async def test_ambiguous_webhook_local_time_uses_first_occurrence() -> None:
    connector = CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))
    [event] = await connector.handle_push(payload({"kind": "mood", "value": 4, "ts": "2026-10-25T02:30"}))
    assert event.ts.isoformat() == "2026-10-25T02:30:00+02:00"


@pytest.mark.parametrize(
    ("item", "message"),
    [
        (None, r"event\[1\].*object"),
        ({"kind": "steps", "value": 1, "unit": "private-value"}, r"event\[1\].*count"),
        ({"kind": "custom.lifts", "value": 1}, r"event\[1\].*unit"),
        ({"kind": "steps", "value": float("nan")}, r"event\[1\].*finite"),
        ({"kind": "steps", "value": 1, "attributes": {"non_scalar": [1]}}, r"event\[1\].*attributes"),
        (
            {"kind": "sleep", "value": 1, "ts": "2026-01-02T01:00Z", "end_ts": "2026-01-01T01:00Z"},
            r"event\[1\].*end_ts",
        ),
    ],
)
async def test_webhook_reports_index_of_invalid_event(item: object, message: str) -> None:
    body = payload({"events": [{"kind": "steps", "value": 1}, item]})
    with pytest.raises(PayloadError, match=message) as error:
        await CONNECTOR(ConnectorSettings({})).handle_push(body)
    assert "private-value" not in str(error.value)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (payload({"events": [{"kind": "steps", "value": 1}] * 1001}), "1000"),
        (payload({"events": {}}), "array"),
        (PushPayload("application/json", {}, body=b" " * (5 * 1024 * 1024 + 1)), "5 MiB"),
        (PushPayload("application/json", {}, body=b"{wrong"), "JSON"),
        (PushPayload("application/json", {}), "body"),
    ],
)
async def test_webhook_rejects_bad_envelopes(body: PushPayload, message: str) -> None:
    with pytest.raises(PayloadError, match=message):
        await CONNECTOR(ConnectorSettings({})).handle_push(body)
