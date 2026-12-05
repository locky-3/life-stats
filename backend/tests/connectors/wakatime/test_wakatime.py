from base64 import b64encode
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
import time_machine

from statquest.connectors.wakatime import CONNECTOR
from statquest.contracts import ConnectorAuthError, ConnectorConfigError, ConnectorError, ConnectorSettings

_KEY = "FAKE_WAKATIME_API_KEY"
_AUTH = "Basic " + b64encode(_KEY.encode()).decode()
_NOW = datetime(2026, 12, 5, 23, 30, tzinfo=UTC)
_BASE = "https://wakatime.com/api/v1"
_SUMMARIES = "users/current/summaries"


def connector(base: str | None = None) -> CONNECTOR:
    values = {"api_key": _KEY}
    if base is not None:
        values["base_url"] = base
    return CONNECTOR(ConnectorSettings(values, timezone="Europe/Warsaw"))


def summary(day: str, language: str, seconds: int, *projects: str) -> dict[str, object]:
    return {
        "range": {"date": day, "timezone": "Europe/Warsaw"},
        "grand_total": {"total_seconds": seconds, "text": "1 hr"},
        "languages": [{"name": language, "total_seconds": seconds, "percent": 100.0}],
        "projects": [{"name": name, "total_seconds": seconds / len(projects)} for name in projects],
    }


@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_backfill_pages_and_incremental_updates() -> None:
    base = "https://coding.invalid/wakapi/api"
    windows: list[tuple[date, date]] = []
    python_seconds = 1800

    def summaries(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        assert request.headers["Authorization"] == _AUTH
        assert params["timezone"] == "Europe/Warsaw"
        start = date.fromisoformat(params["start"])
        end = date.fromisoformat(params["end"])
        windows.append((start, end))
        if params.get("page") == "2":
            return httpx.Response(200, json={"data": [summary("2026-12-06", "Rust", 90, "demo", "other")]})
        if end == date(2026, 12, 6):
            return httpx.Response(
                200, json={"data": [summary("2026-12-05", "Python", python_seconds, "demo")], "next_page": 2}
            )
        return httpx.Response(200, json={"data": []})

    respx.get(f"{base}/{_SUMMARIES}").mock(side_effect=summaries)
    first = await connector(base).pull(None, {})
    assert windows[0][1] == date(2026, 12, 6)
    assert min(start for start, _ in windows) == date(2026, 9, 8)
    assert max(end - start for start, end in windows) <= timedelta(days=6)
    python, rust = first.events
    assert python.kind == "coding_time"
    assert python.ts.isoformat() == "2026-12-05T00:00:00+01:00"
    assert python.source_event_id == "2026-12-05:Python"
    assert python.value == 30
    assert python.attributes == {"language": "Python", "project": "demo"}
    assert rust.source_event_id == "2026-12-06:Rust"
    assert rust.value == 1.5
    assert rust.attributes == {"language": "Rust"}

    windows.clear()
    python_seconds = 3600
    second = await connector(base).pull(_NOW, first.state)
    assert windows == [(date(2026, 12, 5), date(2026, 12, 6))] * 2
    assert [event.source_event_id for event in second.events] == [
        python.source_event_id,
        rust.source_event_id,
    ]
    assert second.events[0].value == 60


@time_machine.travel(_NOW, tick=False)
@pytest.mark.parametrize("status", [402, 403])
@respx.mock
async def test_backfill_shrinks_windows_when_newer_history_is_available(status: int) -> None:
    earliest = date(2026, 12, 2)

    def summaries(request: httpx.Request) -> httpx.Response:
        start = date.fromisoformat(request.url.params["start"])
        end = date.fromisoformat(request.url.params["end"])
        if start < earliest or (end - start).days > 2:
            return httpx.Response(status, json={"error": "Date range not allowed on the free plan"})
        return httpx.Response(
            200,
            json={
                "data": [
                    summary(str(start + timedelta(days=i)), "Python", 60)
                    for i in range((end - start).days + 1)
                ]
            },
        )

    respx.get(f"{_BASE}/{_SUMMARIES}").mock(side_effect=summaries)
    result = await connector().pull(None, {})
    assert {event.source_event_id for event in result.events} == {
        f"2026-12-{day:02}:Python" for day in range(2, 7)
    }


@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_range_denial_for_today_is_reported() -> None:
    respx.get(f"{_BASE}/{_SUMMARIES}").respond(403, json={"error": "Date range not allowed"})
    with pytest.raises(ConnectorError, match="requested date range"):
        await connector().pull(None, {})


@respx.mock
async def test_default_url_and_health_check() -> None:
    respx.get(f"{_BASE}/{_SUMMARIES}", headers={"Authorization": _AUTH}).respond(json={"data": []})
    assert (await connector().check()).ok


@pytest.mark.parametrize(
    ("status", "headers", "error", "match"),
    [
        (401, {}, ConnectorAuthError, "API key"),
        (403, {}, ConnectorAuthError, "permission"),
        (429, {"Retry-After": "45"}, ConnectorError, "45 seconds"),
        (500, {}, ConnectorError, "HTTP 500"),
    ],
)
@respx.mock
async def test_maps_http_errors(
    status: int, headers: dict[str, str], error: type[ConnectorError], match: str
) -> None:
    respx.get(f"{_BASE}/{_SUMMARIES}").respond(status, headers=headers, json={"error": _KEY})
    with pytest.raises(error, match=match) as exc:
        await connector().pull(_NOW, {})
    assert _KEY not in str(exc.value)


@pytest.mark.parametrize("url", ["file:///tmp", "https://user:pass@example.org/api", "https://"])
async def test_invalid_custom_url(url: str) -> None:
    with pytest.raises(ConnectorConfigError, match="base_url"):
        await connector(url).pull(_NOW, {})


async def test_missing_key() -> None:
    with pytest.raises(ConnectorConfigError, match="api_key"):
        await CONNECTOR(ConnectorSettings({})).pull(None, {})


@respx.mock
async def test_invalid_api_response_fails_without_exposing_body() -> None:
    respx.get(f"{_BASE}/{_SUMMARIES}").respond(json={"data": [_KEY]})
    with pytest.raises(ConnectorError, match="response") as exc:
        await connector().pull(_NOW, {})
    assert _KEY not in str(exc.value)


@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_wakapi_anchors_summary_using_range_start() -> None:
    base = "https://coding.invalid/api/compat/wakatime/v1"
    daily = summary("2026-12-05", "Python", 3600, "demo")
    daily["range"] = {
        "date": "2026-12-06T00:30:57+01:00",
        "start": "2026-12-04T23:00:00Z",
        "end": "2026-12-05T22:59:59Z",
        "timezone": "CET",
    }
    respx.get(f"{base}/{_SUMMARIES}").respond(json={"data": [daily]})
    [event] = (await connector(base).pull(_NOW, {})).events
    assert event.source_event_id == "2026-12-05:Python"
    assert event.ts.isoformat() == "2026-12-05T00:00:00+01:00"


@respx.mock
async def test_hosted_wakatime_personal_oauth_token_uses_bearer_auth() -> None:
    token = "waka_tok_FAKE_TEST_TOKEN"
    respx.get(f"{_BASE}/{_SUMMARIES}", headers={"Authorization": f"Bearer {token}"}).respond(
        json={"data": []}
    )
    result = await CONNECTOR(ConnectorSettings({"api_key": token})).pull(_NOW, {})
    assert result.events == []
