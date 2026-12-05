"""Reviewer-added regression tests (ws-connectors-a, claude review)."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
import time_machine

from statquest.connectors.wakatime import CONNECTOR
from statquest.contracts import ConnectorSettings

_NOW = datetime(2026, 12, 5, 23, 30, tzinfo=UTC)  # 2026-12-06 00:30 in Europe/Warsaw
_URL = "https://wakatime.com/api/v1/users/current/summaries"


@time_machine.travel(_NOW, tick=False)
@respx.mock
@pytest.mark.parametrize(("days_ago", "earliest"), [(5, date(2026, 11, 30)), (100, date(2026, 9, 8))])
async def test_incremental_pull_backfills_days_since_last_sync(days_ago: int, earliest: date) -> None:
    windows: list[tuple[date, date]] = []

    def summaries(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        windows.append((date.fromisoformat(params["start"]), date.fromisoformat(params["end"])))
        return httpx.Response(200, json={"data": []})

    respx.get(_URL).mock(side_effect=summaries)
    connector = CONNECTOR(ConnectorSettings({"api_key": "FAKE_WAKATIME_API_KEY"}, timezone="Europe/Warsaw"))
    last_sync = _NOW - timedelta(days=days_ago)
    await connector.pull(last_sync, {})
    days = {
        start + timedelta(days=offset) for start, end in windows for offset in range((end - start).days + 1)
    }
    assert days == {
        earliest + timedelta(days=offset) for offset in range((date(2026, 12, 6) - earliest).days + 1)
    }
