from urllib.parse import parse_qs

import pytest
import respx
import time_machine

from statquest.connectors.strava import CONNECTOR
from statquest.contracts import ConnectorAuthError, ConnectorError, ConnectorSettings

TOKEN = "https://www.strava.com/api/v3/oauth/token"
ACTIVITIES = "https://www.strava.com/api/v3/athlete/activities"


@pytest.fixture
def strava():
    return CONNECTOR(
        ConnectorSettings(
            {
                "client_id": "123",
                "client_secret": "fake-secret",
                "refresh_token": "fake-original",
            }
        )
    )


def activity(activity_id):
    return {
        "id": activity_id,
        "start_date": "2026-01-02T10:00:00Z",
        "moving_time": 1200,
        "elapsed_time": 1800,
        "distance": 3200,
        "sport_type": "Run",
        "calories": 100,
        "name": "Private Name",
        "map": {"summary_polyline": "Private Route"},
    }


@respx.mock
@time_machine.travel("2026-01-03T00:00:00Z", tick=False)
async def test_paginated_activities_and_rotated_token(strava):
    token = respx.post(TOKEN).respond(json={"access_token": "fake-access", "refresh_token": "fake-rotated"})
    page_one = respx.get(ACTIVITIES, params={"per_page": 100, "page": 1}).respond(
        json=[activity(i) for i in range(1, 101)]
    )
    page_two = respx.get(ACTIVITIES, params={"per_page": 100, "page": 2}).respond(json=[activity(101)])
    respx.get(ACTIVITIES, params={"page": 3}).respond(json=[])
    result = await strava.pull(None, {})
    assert int(page_one.calls.last.request.url.params["after"]) == 1759622400
    assert page_two.calls.last.request.headers["Authorization"] == "Bearer fake-access"
    assert result.state["refresh_token"] == "fake-rotated"
    assert len(result.events) == 303
    events = {event.kind: event for event in result.events if event.source_event_id.startswith("101:")}
    assert {kind: (event.value, event.unit) for kind, event in events.items()} == {
        "workout": (20, "minutes"),
        "distance": (3200, "meters"),
        "active_energy": (100, "kcal"),
    }
    assert events["workout"].attributes == {"sport": "Run", "distance_m": 3200}
    assert events["workout"].end_ts.isoformat() == "2026-01-02T10:30:00+00:00"
    assert not events["distance"].attributes
    page_one.respond(json=[])
    await strava.pull(None, result.state)
    assert parse_qs(token.calls.last.request.content.decode())["refresh_token"] == ["fake-rotated"]
    assert int(page_one.calls.last.request.url.params["after"]) > 1759622400


@respx.mock
@time_machine.travel("2026-01-03T00:00:00Z", tick=False)
async def test_stops_before_exhausted_read_quota_and_resumes(strava):
    token = respx.post(TOKEN).respond(json={"access_token": "fake-access", "refresh_token": "fake-rotated"})
    respx.get(ACTIVITIES, params={"page": 1}).respond(
        json=[activity(i) for i in range(1, 101)],
        headers={"X-ReadRateLimit-Limit": "100,1000", "X-ReadRateLimit-Usage": "100,200"},
    )
    result = await strava.pull(None, {})
    assert len(result.events) == 300
    with pytest.raises(ConnectorError, match="900 seconds"):
        await strava.pull(None, result.state)
    assert token.call_count == 1
    page_two = respx.get(ACTIVITIES, params={"page": 2}).respond(json=[])
    with time_machine.travel("2026-01-03T00:15:00Z", tick=False):
        resumed = await strava.pull(None, result.state)
    assert resumed.events == []
    assert page_two.calls.last.request.url.params["before"] == "1767398400"


@respx.mock
@time_machine.travel("2026-01-03T00:00:00Z", tick=False)
async def test_retry_after_429_preserves_rotated_token_in_process(strava):
    token = respx.post(TOKEN).respond(json={"access_token": "fake-access", "refresh_token": "fake-rotated"})
    route = respx.get(ACTIVITIES).respond(429, headers={"Retry-After": "4"})
    with pytest.raises(ConnectorError, match="4 seconds"):
        await strava.pull(None, {})
    route.respond(200, json=[])
    with time_machine.travel("2026-01-03T00:00:05Z", tick=False):
        await strava.pull(None, {})
    assert parse_qs(token.calls.last.request.content.decode())["refresh_token"] == ["fake-rotated"]


@respx.mock
async def test_strava_401_is_auth_error(strava):
    respx.post(TOKEN).respond(json={"access_token": "fake-access", "refresh_token": "fake-rotated"})
    respx.get(ACTIVITIES).respond(401, text="private-provider-response")
    with pytest.raises(ConnectorAuthError, match="authorization") as exc:
        await strava.pull(None, {})
    assert "private-provider-response" not in str(exc.value)


@respx.mock
@time_machine.travel("2026-01-03T00:00:00Z", tick=False)
async def test_recent_window_replays_late_uploaded_activity(strava):
    respx.post(TOKEN).respond(json={"access_token": "fake-access", "refresh_token": "fake-rotated"})
    page_one = respx.get(ACTIVITIES, params={"page": 1}).respond(json=[])
    first = await strava.pull(None, {})
    page_one.respond(json=[activity(1)])
    respx.get(ACTIVITIES, params={"page": 2}).respond(json=[])
    with time_machine.travel("2026-01-03T01:00:00Z", tick=False):
        second = await strava.pull(None, first.state)
    assert int(page_one.calls.last.request.url.params["after"]) < 1767348000
    assert {event.source_event_id for event in second.events} == {
        "1:workout",
        "1:distance",
        "1:active_energy",
    }


@respx.mock
async def test_strava_code_exchange_sends_form_credentials():
    from statquest.connectors.strava.authorize import exchange

    route = respx.post(TOKEN).respond(json={"access_token": "fake-access", "refresh_token": "fake-refresh"})
    redirect = "http://127.0.0.1:8765/callback"
    tokens = await exchange("123", "fake-secret", "fake-code", redirect)
    assert tokens.refresh_token == "fake-refresh"
    assert parse_qs(route.calls.last.request.content.decode()) == {
        "client_id": ["123"],
        "client_secret": ["fake-secret"],
        "grant_type": ["authorization_code"],
        "code": ["fake-code"],
        "redirect_uri": [redirect],
    }
