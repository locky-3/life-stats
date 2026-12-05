"""Spotify recently played history."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
from pydantic import BaseModel, Field

from statquest.connectors.spotify._oauth import (
    HTTP_TIMEOUT,
    OAuthPullConnector,
    Tokens,
    aware_timestamp,
    parse_tokens,
    request_json,
)
from statquest.contracts import ConnectorError, Event, PullResult

TOKEN_URL = "https://accounts.spotify.com/api/token"  # noqa: S105
RECENT_URL = "https://api.spotify.com/v1/me/player/recently-played"


class Artist(BaseModel):
    name: str


class Track(BaseModel):
    id: str
    name: str
    duration_ms: int = Field(ge=0)
    artists: list[Artist]


class UnidentifiedTrack(BaseModel):
    id: None = None


class Play(BaseModel):
    played_at: str
    track: Track | UnidentifiedTrack


class HistoryPage(BaseModel):
    items: list[Play]
    next: str | None = None


async def request_tokens(
    client: httpx.AsyncClient, client_id: str, client_secret: str, data: dict[str, str]
) -> Tokens:
    payload, _ = await request_json(
        client, "POST", TOKEN_URL, data=data, auth=httpx.BasicAuth(client_id, client_secret)
    )
    return parse_tokens(payload)


def _next_cursor(link: str) -> tuple[str, int]:
    try:
        url = urlsplit(link)
        if url._replace(query="").geturl() == RECENT_URL:
            params = parse_qs(url.query, max_num_fields=4)
            for key in ("before", "after"):
                if key in params and len(params[key]) == 1:
                    return key, int(params[key][0])
    except ValueError:
        pass
    raise ConnectorError("Spotify returned an invalid pagination cursor")


class SpotifyConnector(OAuthPullConnector):
    id = "spotify"
    display_name = "Spotify"
    description = "Track time spent listening to recently played tracks."
    default_interval_minutes = 30
    docs_url = "docs/connectors/spotify.md"

    async def pull(self, since: datetime | None, state: dict[str, object]) -> PullResult:
        floor = int((datetime.now(UTC) - timedelta(days=90)).timestamp() * 1000)
        saved = state.get("cursor_ms")
        after = max(floor, saved) if isinstance(saved, int) else floor
        if since is not None and not isinstance(saved, int):
            after = max(floor, int(aware_timestamp(since, self.settings.timezone).timestamp() * 1000))
        newest = after
        events: dict[str, Event] = {}
        cursor = ("after", after)
        seen = {cursor}
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            tokens = await request_tokens(
                client,
                self.settings.require("client_id"),
                self.settings.require("client_secret"),
                {"grant_type": "refresh_token", "refresh_token": self.settings.require("refresh_token")},
            )
            remaining = 50
            while remaining:
                payload, _ = await request_json(
                    client,
                    "GET",
                    RECENT_URL,
                    params={"limit": remaining, cursor[0]: cursor[1]},
                    access_token=tokens.access_token,
                )
                try:
                    page = HistoryPage.model_validate(payload)
                    for play in page.items[:remaining]:
                        end = aware_timestamp(datetime.fromisoformat(play.played_at), self.settings.timezone)
                        played_ms = int(end.timestamp() * 1000)
                        newest = max(newest, played_ms)
                        if played_ms > after and isinstance(play.track, Track):
                            event = self._event(play.played_at, end, play.track)
                            events[event.source_event_id] = event
                except (ValueError, OverflowError):
                    raise ConnectorError("Spotify returned an invalid play history") from None
                remaining -= len(page.items)
                if remaining <= 0 or not page.items or not page.next:
                    break
                cursor = _next_cursor(page.next)
                if cursor[0] == "before" and cursor[1] <= after:
                    break
                if cursor in seen:
                    raise ConnectorError("Spotify returned a repeated pagination cursor")
                seen.add(cursor)
        return PullResult(list(events.values()), {**state, "cursor_ms": newest})

    def _event(self, played_at: str, end: datetime, track: Track) -> Event:
        return Event(
            source=self.id,
            source_event_id=f"{played_at}:{track.id}",
            kind="music_listen",
            ts=end.astimezone(UTC) - timedelta(milliseconds=track.duration_ms),
            end_ts=end,
            value=track.duration_ms / 60_000,
            unit="minutes",
            attributes={
                "track": track.name,
                "artist": ", ".join(artist.name for artist in track.artists),
            },
        )


CONNECTOR = SpotifyConnector
