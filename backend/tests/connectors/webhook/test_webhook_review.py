"""Reviewer-added regression tests (ws-connectors-a, claude review). Remove the xfail marks once fixed."""

import json

import pytest
import time_machine

from statquest.connectors.webhook import CONNECTOR
from statquest.contracts import ConnectorSettings, PayloadError, PushPayload


def payload(data: object) -> PushPayload:
    return PushPayload("application/json", {}, body=json.dumps(data).encode())


@pytest.mark.xfail(
    strict=True,
    reason="review: id-less, ts-less events hash only the raw input, so a daily "
    '{"kind":"mood","value":4} overwrites the previous day\'s row (silent history loss)',
)
async def test_identical_readings_without_id_or_ts_on_different_days_are_distinct() -> None:
    connector = CONNECTOR(ConnectorSettings({}))
    with time_machine.travel("2026-01-01T20:00:00Z", tick=False):
        [monday] = await connector.handle_push(payload({"kind": "mood", "value": 4}))
    with time_machine.travel("2026-01-02T20:00:00Z", tick=False):
        [tuesday] = await connector.handle_push(payload({"kind": "mood", "value": 4}))
    # Same (source, source_event_id) => core upserts tuesday over monday and monday's mood is gone.
    assert monday.source_event_id != tuesday.source_event_id


@pytest.mark.xfail(strict=True, reason="review: an unknown built-in kind is reported as 'unit is required'")
async def test_unknown_kind_error_names_the_kind() -> None:
    with pytest.raises(PayloadError, match=r"event\[0\].*kind"):
        await CONNECTOR(ConnectorSettings({})).handle_push(payload({"kind": "stepz", "value": 1}))
