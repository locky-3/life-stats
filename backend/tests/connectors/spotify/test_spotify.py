from urllib.parse import parse_qs

import httpx
import pytest
import respx
import time_machine

from statquest.connectors.spotify import CONNECTOR
from statquest.connectors.spotify._oauth import callback_result
from statquest.contracts import ConnectorAuthError, ConnectorError, ConnectorSettings

TOKEN = "https://accounts.spotify.com/api/token"
RECENT = "https://api.spotify.com/v1/me/player/recently-played"


@pytest.fixture
def spotify():
    return CONNECTOR(
        ConnectorSettings(
            {
                "client_id": "fake-client",
                "client_secret": "fake-secret",
                "refresh_token": "fake-refresh",
            }
        )
    )


def play(at, track_id):
    return {
        "played_at": at,
        "track": {
            "id": track_id,
            "name": "Test Track",
            "duration_ms": 180_000,
            "artists": [{"name": "Test Artist"}],
        },
    }


@respx.mock
@time_machine.travel("2025-12-02T00:00:00Z", tick=False)
async def test_recent_plays_and_cursor(spotify):
    token = respx.post(TOKEN).respond(json={"access_token": "fake-access"})
    initial = respx.get(RECENT, params={"limit": "50", "after": "1764547200000"}).respond(
        json={
            "items": [play("2025-12-01T00:06:00Z", "a")],
            "next": f"{RECENT}?limit=50&before=1764547560000",
        }
    )
    respx.get(RECENT, params={"limit": "49", "before": "1764547560000"}).respond(
        json={
            "items": [play("2025-12-01T00:03:00Z", "b"), play("2025-11-30T23:59:00Z", "old")],
            "next": None,
        }
    )
    result = await spotify.pull(None, {"cursor_ms": 1764547200000})
    assert parse_qs(token.calls.last.request.content.decode()) == {
        "grant_type": ["refresh_token"],
        "refresh_token": ["fake-refresh"],
    }
    assert initial.calls.last.request.headers["Authorization"] == "Bearer fake-access"
    assert result.state["cursor_ms"] == 1764547560000
    assert [event.source_event_id for event in result.events] == [
        "2025-12-01T00:06:00Z:a",
        "2025-12-01T00:03:00Z:b",
    ]
    first = result.events[0]
    assert (first.kind, first.value, first.unit) == ("music_listen", 3, "minutes")
    assert first.ts.isoformat() == "2025-12-01T00:03:00+00:00"
    assert first.attributes == {"track": "Test Track", "artist": "Test Artist"}


@respx.mock
@pytest.mark.parametrize(
    ("status", "error", "match"),
    [
        (401, ConnectorAuthError, "authorization"),
        (429, ConnectorError, "23 seconds"),
    ],
)
async def test_api_errors(spotify, status, error, match):
    respx.post(TOKEN).respond(json={"access_token": "fake-access"})
    respx.get(RECENT).mock(
        return_value=httpx.Response(status, headers={"Retry-After": "23"}, text="private-provider-response")
    )
    with pytest.raises(error, match=match) as exc:
        await spotify.pull(None, {})
    assert "private-provider-response" not in str(exc.value)


def test_loopback_requires_matching_state():
    assert callback_result("/callback?state=wrong&code=fake-code", "fake-state", "scope") is None
    assert callback_result("/other?state=fake-state&code=fake-code", "fake-state", "scope") is None
    assert callback_result("/callback?state=fake-state&code=fake-code", "fake-state", "scope") == (
        "fake-code",
        True,
    )
    assert callback_result("/callback?state=fake-state&code=fake-code&scope=read", "fake-state", "scope") == (
        None,
        True,
    )
    assert callback_result("/callback?state=fake-state&error=access_denied", "fake-state", "scope") == (
        None,
        True,
    )
