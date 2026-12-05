"""Reviewer-added regression tests (ws-connectors-a, claude review). Remove the xfail marks once fixed."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
import time_machine

from statquest.connectors.wakatime import CONNECTOR
from statquest.contracts import ConnectorSettings

_NOW = datetime(2026, 12, 5, 23, 30, tzinfo=UTC)  # 2026-12-06 00:30 in Europe/Warsaw
_URL = "https://wakatime.com/api/v1/users/current/summaries"


@pytest.mark.xfail(
    strict=True,
    reason="review: incremental pulls only fetch today and yesterday, so days between the last "
    "successful sync and yesterday (app stopped, network down) are never fetched",
)
@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_incremental_pull_backfills_days_since_last_sync() -> None:
    windows: list[tuple[date, date]] = []

    def summaries(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        windows.append((date.fromisoformat(params["start"]), date.fromisoformat(params["end"])))
        return httpx.Response(200, json={"data": []})

    respx.get(_URL).mock(side_effect=summaries)
    connector = CONNECTOR(ConnectorSettings({"api_key": "FAKE_WAKATIME_API_KEY"}, timezone="Europe/Warsaw"))
    last_sync = _NOW - timedelta(days=5)  # 2026-12-01 00:30 local
    await connector.pull(last_sync, {})
    assert min(start for start, _ in windows) <= date(2026, 12, 1)
    assert max(end for _, end in windows) == date(2026, 12, 6)
